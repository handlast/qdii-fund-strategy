# Project Memory

Last updated: 2026-12-03 (Asia/Shanghai)

This file records confirmed project decisions so future work does not reopen settled questions.

## Current Snapshot (2026-12-03)

- **confirmed (research-only Shanghai/Shenzhen equity panel smoke, 2026-12-03):**
  使用 BaoStock `0.9.4`、单连接顺序拉取完成 200 只混合样本，覆盖
  2018-01-01..2026-12-01、360,097 行、22 只窗口内退市股和 45 只历史 ST 股；
  9 个年度 Parquet 分片和 manifest 已原子发布。6 个纯量价因子、5/20 日
  T+1 开盘收益、5-MAD、市值中性化、Z-Score、去最小 20% 市值和可交易压力集
  均已输出；7 个历史决策日的截断前缀复跑全部 `pass`。BaoStock `0.9.4` 明确
  不支持 `bj.*`，因此本轮仅为沪深覆盖，不能表述为完整全 A 股。研究可信度仍因
  缺少历史 PIT 行业中性化而 `blocked`，`gate_unlock=false`、
  `production_allowed=false`。全市场拉取尚未执行。
  [Smoke 报告](../reports/cn_equity_panel_smoke/README.md) ·
  [归档](../工具与模板/技能迭代/归档/2026-12-03-cn-equity-panel-smoke/归档报告.md). 研究首跑约
  `127.8s`，内容缓存命中约 `1.29s`，纯标准库最终结果快路径实测
  `0.072–0.075s`；原始日线按缺失日期增量追加，研究缓存按内容指纹失效，
  `--clean-cache --clean-only` 只把已知缓存移入 `cache_trash`。

- **confirmed (decision, 2026-12-02):** Laya 退出当前研究路线和后续决策链。
  不再运行新的 Laya 推理、筛选、排序、调参或微调实验，也不再把它接入
  研究建议、复核名单、配置、T 或生产流程。既有权重、标注、脚本、原始数据
  和全部报告保留，只作为历史证据与可复现基线；当前人工复核改用确定性规则
  和原文证据。Gate、`positions.db`、冻结权重和生产权限不变。

- **confirmed (research-only Laya aligned revision pilot v2, 2026-12-02):**
  重新抓取 31 个报告期、112,139 条业绩预告完整字段，按“同股票、同报告期、
  利润指标共享同一上年同期基数”构造 16 对修订。CNInfo 新旧原因正文同时
  命中 10/16，另保留 26 份原文 PDF 并逐份校验 SHA-256。独立模型盲评
  16 对为 `yes/no/unclear=11/5/0`；冻结 Laya 仍为 `16/0/0` 全判 yes。
  Laya `P(yes)` 排序 AUC `0.473`，前 5 命中 `3/5`；数值变化为 `4/5`，
  简单文本规则为 `5/5`。在新旧正文均核验的 10 对子集中，Laya `4/5`、
  数值规则 `4/5`、简单文本规则 `5/5`。因此当前冻结流程没有显示 Laya
  相对简单规则的复核增量，不应准入为审批队列；独立人工金标仍待完成，
  Gate、冻结权重和生产权限均未改变。[报告](../reports/laya_revision_aligned_pilot_v2/summary.md)

- **superseded (research-only Laya revision evidence pointer v1, 2026-12-02):**
  新增 `scripts/laya_revision_evidence_cards.py`。候选队列继续由确定性规则
  先选，Laya 只对原文片段做支持度排序并给出变化关系、驱动类别提示，不能
  决定谁入队，也不输出交易判断。对 10 对公告正文已核验候选中的规则前 5
  生成证据卡，合计 35 个模型任务，输入截断 0；新版/旧版引文均逐字回填，
  原文数字 5/5 卡通过来源校验并附 CNInfo 公告链接。由于引文支持概率仍低，
  5/5 卡均标记 `needs_manual_quote_check`；分类标签只作提示，不作结论。
  专项测试 `17 passed`，Ruff、格式和编译通过；该岗位已按 2026-12-02
  退役决策停止使用，入口须显式加 `--historical-replay` 才能复放。
  [证据卡](../reports/laya_revision_evidence_cards_v1/cards.md)

- **confirmed (research-only gold macro decouple v2, 2026-12-02):** 新增
  `scripts/laya_gold_timing_v2.py` 与无 Laya 的
  `scripts/gold_macro_trend.py`。冻结口径为黄金战略仓 10%、战术仓最多 5%、
  新订单目标总仓 15%，允许 0.5 个百分点价格漂移后风险减仓；只使用
  `000216`、`511010`、SGE 与宏观/研报数据，不碰股票、期货或杠杆。
  `2025-01-02..2026-11-27` 探索性回放中，Laya+宏观/趋势累计 `5.10%`、
  年化对数增长 `2.73%`，仅宏观/趋势为 `5.39%`/`2.87%`，Laya 增量约
  `-0.15%`；压力费率下为 `4.29%`。当前 `2026-12-01`、组合 10,000 元、
  黄金底仓 1,000 元为 `HOLD`，买卖 0 元，原因是 Laya 60 日窗口无新研报。
  数据与策略检查 `PASS`，专项测试 `8 passed`；`2025-2026` 已被实现调试查看，
  不是纯净盲测，基础 Laya 预训练边界仍未证明。研究-only，Gate 仍为
  `BACKTEST_CREDIBILITY_BLOCKED`。[报告](../reports/laya_gold_timing_v2/summary.md)
  · [归档](../工具与模板/技能迭代/归档/2026-12-02-gold-macro-decouple/归档报告.md).

- **confirmed (research-only Laya first-hand Step 1, 2026-11-30):** 已拉取
  2019Q1–2026Q3 共 31 个报告期的 110,991 条业绩预告，`业绩变动原因`
  非空率 94.66%。申万官方分类历史与巨潮行业名称完成映射，27/27 只 ETF
  均获得行业映射，预告记录覆盖率为 33.52%。行业净预喜率与未来 20/60 日
  ETF 收益的 Rank IC 在 2019–2022、2023–2026 和全区间均为负，未显示
  正向预测能力。行业映射为当前分类，非历史 as-of，仍有映射时点偏差；
  ETF 后复权收盘价不是获批 NAV，Gate 保持关闭。[报告](../reports/laya_firsthand_step1/summary.md) · [归档](../工具与模板/技能迭代/归档/2026-11-30-laya-firsthand-step1/归档报告.md).

- **confirmed (research-only v1.0 decision, 2026-11-30):** 按用户决定锁定 B2：27 只行业 ETF 等权占 60%，`511010` 占 40%，按月再平衡；E1/E2/E3 不纳入 v1.0 核心策略。2019–2022 与 2023–2026 两段研究覆盖八个自然年，但前者为一次性投入、后者为逐日定投，前者未测试 E3，不能表述为同口径连续八年回测或 E3 跨八年验证。Laya V2 epoch-03 定位为独立人工研报精选工具，输出不作为策略交易开关；历史研究脚本和历史结果保留。正式 Gate 仍为 `BACKTEST_CREDIBILITY_BLOCKED`，不允许实盘或生产执行。[2019–2022](../reports/equity_rotation_oos_2019_2022/summary.md) · [2023–2026](../reports/equity_rotation_v1/summary.md).

- **confirmed (research-only equity rotation OOS and suite closure, 2026-11-30):** 27 industry ETFs plus `511010`, `2019-01-02..2022-12-30`, 28/28 HFQ coverage with as-of listing eligibility. Bond-Only/B2/E1/E2 cumulative returns were `10.87%/46.64%/21.10%/14.40%` and maximum drawdowns `-4.87%/-16.36%/-26.63%/-16.12%`; 2023–2026 E2 annual turnover remained `308.77%`. The credential-pattern false positives and module-state order pollution are repaired; full suite passed with `1726 passed, 3 skipped, 0 failed, 52 subtests passed`, and Ruff/format/diff checks passed. `positions.db`, Gate, frozen weights, and production permissions were unchanged. HFQ exchange closes and idealized T+1 close execution remain research limits. [Report](../reports/equity_rotation_oos_2019_2022/summary.md) · [Metrics](../reports/equity_rotation_oos_2019_2022/summary.json) · [Archive](../工具与模板/技能迭代/归档/2026-11-30-equity-rotation-oos-2019-2022/归档报告.md).

- **confirmed (research-only monthly equity rotation, 2026-11-30):** 27 industry ETFs plus `511010`, 2023-01-03..2026-11-27, 945 trading days; one-way cost 0.05%, month-end T rankings and T+1 close rebalancing to 60/40. Bond-Only/B2/E1/E2/E3 cumulative returns were `12.07%/7.99%/7.68%/8.41%/6.77%`; maximum drawdowns were `-1.55%/-17.42%/-23.62%/-10.36%/-23.18%`. The unconfirmed funding assumption reuses the V2 daily DCA total, which is `405` each day in this sample. B2 now resets the 27 equity weights monthly, unlike V2's quarterly/band trigger. Six focused tests, Ruff, and format checks passed; the full suite was not run. HFQ exchange prices, the fixed retrospective universe, and idealized T+1 close execution limit the inference; Gate and production permissions are unchanged. [Report](../reports/equity_rotation_v1/summary.md) · [Metrics](../reports/equity_rotation_v1/summary.json) · [Archive](../工具与模板/技能迭代/归档/2026-11-30-equity-rotation-v1/归档报告.md).

- **confirmed (research-only DCA HFQ rebalance sensitivity, 2026-11-30):** AKShare produced complete HFQ closes for the registry's 27 industry ETFs plus `511010`, 28/28 aligned over 945 trading days (`2023-01-03..2026-11-27`) with no empty tables, NaN, or nonpositive closes. With 0.05% one-way ETF costs and T-to-T+1 execution, A/B1/B2/B3 cumulative returns were `0.36%/5.43%/6.84%/8.11%`, maximum drawdowns `-30.51%/-20.66%/-17.28%/-14.06%`, and annualized turnover `46.66%/58.96%/60.83%/61.61%`. B1/B2/B3 use quarterly or five-percentage-point drift rebalance triggers. Ruff, format, compile, a deterministic report rebuild, and focused V1/V2 tests pass. The then-residual credential and module-state test failures were subsequently repaired; the latest full suite result is in the `equity rotation OOS and suite closure` entry above. These HFQ exchange closes remain research inputs, not approved NAV evidence; `research_only=true`, `backtest_credibility=BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`, and `production_allowed=false` are unchanged. [Report](../reports/dca_upgrade_v2/summary.md) · [Metrics](../reports/dca_upgrade_v2/summary.json) · [Data check](../data/research/etf_hfq_2023_2026/data_check.json) · [归档](../工具与模板/技能迭代/归档/2026-11-30-dca-upgrade-v2/归档报告.md).

- **confirmed (research-only DCA upgrade ablation, 2026-11-30):** 27 ETFs, 2023-01-03..2026-11-27; local 511010 history was incomplete or unavailable, so the safe asset is 0% cash. With 0.05% one-way ETF friction, A/B/C/D time-weighted cumulative returns were `-9.96%/-5.17%/-6.28%/-9.58%`, and maximum drawdowns were `-34.17%/-24.84%/-19.33%/-18.00%`; the zero-cost A reproduced prior `-9.58%/-34.16%`. In 2025, A/B/C/D returned `20.52%/14.42%/11.57%/9.62%`; in 2026 YTD, the corresponding within-year drawdowns were `-34.17%/-24.84%/-19.33%/-18.00%`. MA60 confirmations and quarterly rebalance sizing use T close and execute T+1; D keeps defensive sleeves outside its core 70/30 rebalance. Eight tests, Ruff, format, compile, and a 4×945-day reconciliation passed. ETF prices are unadjusted, omit distributions, and are not approved NAV evidence; Gate remains blocked. [Report](../reports/dca_upgrade_v1/summary.md) · [Metrics](../reports/dca_upgrade_v1/summary.json) · [归档](../工具与模板/技能迭代/归档/2026-11-30-dca-upgrade-v1/归档报告.md).

- **confirmed (research-only external-filter backtest, 2026-11-30):** 27 ETFs, 2023-01-03..2026-11-27, with 200 intervention-count-matched placebos per strategy. DCA A/B-median/C annualized returns were `-2.55%/-2.60%/-2.73%` and C interventions were `1,446`; T returns were `0.14%/0.06%/-0.09%` and C interventions were `409`. For C outperforming B, annualized/Sharpe/drawdown one-sided p-values were DCA `1.0000/0.9950/1.0000` and T `0.9900/0.9900/0.7214`; no improvement was demonstrated. T placebo draws are conditioned on buy opportunities and repaired to preserve actual counts. ETF close prices are unadjusted and omit distributions; V2 and policy outputs are retrospective, so this is not a point-in-time or independent out-of-sample test. The research Gate remains blocked. [Report](../reports/external_filter_v1/backtest_summary.md) · [Metrics](../reports/external_filter_v1/backtest_summary.json) · [归档](../工具与模板/技能迭代/归档/2026-11-30-etf-external-filter-v1/归档报告.md).

- **confirmed (research-only ETF data integration, 2026-11-30):** `data/research/unified_etf_registry.json` covers the same 27 priced ETFs; 1,649/3,000 V2 reports and 678/5,199 PolicyClaims match (673/5,056 validated observed claims). `data/research/etf_daily_state.jsonl` contains 25,515 ETF-date rows for 2023-01-03..2026-11-27, with 8,006 report-populated and 516 policy-populated windows; `data/research/etf_daily_state.coverage.json` records coverage and exclusions. Windows use publication dates through T, inclusive, and T-13; the V2 predictions and policy extractions were produced retrospectively and are not proof of historical real-time availability. The daily report accepts `--checkpoint`, records the weight SHA-256, and an offline epoch-03 inference succeeded. Focused tests: 28 passed; Ruff, format, compilation, and row-by-row window checks passed. This does not change Gate, production status, positions, validation gold, or V2 weights.

- **pending (IC research usability):** 用户指出 IC 框架过度防御，研究入口应允许展示可计算的 IC、每期样本量和有效期数，并说明数据口径与局限。当前 `ic_suite full` 默认最近 12 个月，IC 汇总默认要求 12 个有效截面，末期未来净值不足时可能不足 12 期；默认每截面至少 30 只，full CLI 未暴露该门槛。IC 相关任务仍受运行时 Gate 约束，具体解除范围和实现待处理。收益起点陈旧、因子可得时间、Walk-forward 收益终点及显著性口径也待核对修正。上述为审查结论，尚未修改 IC 框架或解除运行时 Gate。
- **confirmed (research-only Laya V1, verified; supersedes full950 training-not-started and full3000 pending):** 3,000 篇按风险 × 趋势切分为训练 2,400（风险 61）和只读验证 600（风险 15）；原 190 篇金标全部保留，新增 2,050 篇精确分为训练 1,640 / 验证 410，ID 与归一化模型输入均零交叉。验证集 SHA-256 为 `003de2e389bff6a771bb42651c30580f1a456e9a4d00386ac295ef304c2d1dd3`。仅对风险任务复制 2 条，形成 2,522 行/7,322 个任务；dry-run 零跳过，原版权重、冻结编码器、`soft-ce`、2 epochs 训练完成，最终权重 SHA-256 为 `a3c5540317cc7353fb9e61e524c2314e2582ecd4c8425bb9864f78aa8b997a31`。 [V1 双口径验收报告](../reports/laya_finetune/full3000/acceptance_report.md) · [归档报告](../工具与模板/技能迭代/归档/2026-11-30-laya-full3000-v1/归档报告.md)
- **confirmed (research-only Laya V1 evaluation; negative risk result):** A 口径原 190 篇中，风险 P/R/F1/FPR 从 `5.41%/75.00%/10.08%/57.69%` 变为 `0/0/0/0`，趋势 Macro-F1 从 `0.4125` 降至 `0.3921`，证据 Spearman 从 `-0.0668` 升至 `0.2696`。B 口径 600 篇风险计数 `TP/FP/TN/FN=0/0/585/15`，趋势 Macro-F1 `0.3681`，证据 Spearman `0.3248`；V1 风险头全判负，因此 0% 误报率是退化结果而非误报压力改善。跨年均衡组 201 篇中同样零正预测、2 篇漏报。5 个抽样风险错误均为漏报。研究仍为 research-only，未放宽规则、未补充样本，不得写入正式研究输入或下游信号。
- **confirmed (research-only Laya V2, verified; supersedes V1 as latest fine-tune):** V1 风险概率在 600 篇上的 ROC-AUC 为 `0.631966`、PR-AUC 为 `0.040209`；15 个正例概率 min/median/max 为 `0.0433/0.0806/0.1544`，585 个负例为 `0.0075/0.0644/0.2342`，0.5 阈值零正预测。诊断结论为弱排序能力叠加阈值/校准错位，而非单纯 0.5 阈值偏高。V2 严格从原版权重重新训练，保持训练集与只读验证集不变；全量解冻编码器、风险与趋势反频类别加权 CE、编码器/分类头学习率 `2e-5/1e-4`、10% warmup+cosine、4 epochs、无过采样。最佳综合 checkpoint 为 epoch-03，权重 SHA-256 `5108d77b13393eb4ec8d660a3518f1093370005b71cb7dcd1b8f4498f06e6bc0`。 [V2 双口径与阈值扫描](../reports/laya_finetune/full3000-unfreeze-v2/acceptance_report.md) · [归档报告](../工具与模板/技能迭代/归档/2026-11-30-laya-full3000-v2/归档报告.md)
- **confirmed (research-only Laya V2 evaluation; ranking improved, calibration unresolved):** 全量 600 篇风险 ROC-AUC `0.810940`、PR-AUC `0.223150`；0.5 阈值 P/R/F1/FPR 为 `40.00%/13.33%/20.00%/0.51%`，`TP/FP/TN/FN=2/3/582/13`。趋势 Macro-F1 `0.622385`，证据 Spearman ρ `0.719900`。0.3/0.4/0.5/0.6 扫描下召回均为 `13.33%`，最高 F1 在 0.6 为 `22.22%`；排序显著恢复但仍有 13 个正例低于 0.3，不能视为已完成独立阈值校准。跨年均衡组 201 篇在所有扫描阈值均为零正预测、2 篇漏报，因此其 `FPR=0` 是退化值，不能解释为自然分布误报压力已解决。研究仍为 research-only，未改冻结数据、未放宽规则、未补样；不得写入正式研究输入、下游信号、Gate 或生产。
- **confirmed (research-only Laya V2 market validation; negative, V3 not justified):** 低阈值复扫显示风险 0.01 时 Recall `60.00%`、FPR `17.09%`；0.03/0.05 时 Recall 均 `40.00%`，FPR `9.91%/7.18%`，因此 0.03 被 0.05 支配；Top 1%/3%/5% 的 Recall 为 `13.33%/20.00%/26.67%`，FPR 为 `0.68%/2.56%/4.44%`。冻结 epoch-03 对 `full3000` 的 3,000 篇完成全量推理（9,000 任务、零跳过），预测 SHA-256 为 `0f679348b252817e82c17449d78983507570bc69c93ef8bb244d352618a6db64`；3,000 篇中 1,620 篇可映射到 27 只 2023 年前已存续的行业 ETF，价格覆盖 2023-01-03..2026-11-27，主回测评到 2026-07。1/3/6 个月 ETF 横截面 IC/ICIR 分别为 evidence `-0.0223/-0.0081/-0.0074`、trend `0.0021/0.0157/0.0321`、risk `0.0492/-0.0290/0.0148`，均无稳定方向。月度 Top-3 等权测试中 A 原脚本累计 `29.04%`、年化 `7.37%`、Sharpe `0.383`、最大回撤 `-39.10%`；C 原脚本 + Laya V2 为 `42.28%`、`10.34%`、`0.443`、`-39.10%`；1,000 次随机安慰剂中位数累计 `-0.75%`，C 对安慰剂单尾 p=`0.1718`。C−A 平均月度超额 `0.28%`，但正贡献前三个月占 `61.12%`，剔除后平均超额 `-0.35%`，下行捕获率 `0.946`，最大回撤与 A 相同。结论：现有感知层不能证明可赚钱或可靠避雷，市场证据不支持直接投入 V3 微调。 [市场验证报告](../reports/laya_finetune/full3000-unfreeze-v2/historical_market/analysis/backtest_report.md) · [归档报告](../工具与模板/技能迭代/归档/2026-11-30-laya-market-v2/归档报告.md)
- **confirmed (research-only model benchmark):** 在 57 条确定性标题线索样本上，Xing4.1-Preview 为 `57.9%` 准确率、宏 F1 `0.387`、正/中性 AUC `0.775`，60 条串行耗时 `242.6` 秒；Laya 为 `36.8%`、`0.193`、`0.707`，耗时 `22.0` 秒。Laya 当前只适合快速预排序/路由，不是可信的最终离散分类器。
- **confirmed (research-only policy benchmark):** 政策红头 30+30 样本中，Xing4.1 覆盖 `54/60`、准确率 `63.0%`、宏 F1 `0.616`；Laya 准确率 `51.7%`、宏 F1 `0.501`，红头召回仅 `9/30`。500 条现有审计由结构化发文字号定义（`410` 条有文号、`90` 条无），红头准入应先做结构化解析，模型只复核缺失或冲突，不能以模型理由代替文号证据。
- **confirmed (configuration):** 普通 OpenAI-compatible lane 默认 SiliconFlow `https://api.siliconflow.cn/v1`、免费 `THUDM/GLM-4-9B-0414`；密钥只从 `llm/.env` 或进程环境加载，`llm/.env` 已被 Git 忽略。默认模型的 20 条红头测试为 `50%` 准确率且全部判红头，只能作为通用低成本模型。
- **confirmed (implementation, verified, research-only):** 行业研报信号 V1 逐字校验申万代码与名称，缓存 PDF 首页前 600 字，并在“风险提示 / 投资风险 / 免责声明”等标记前立即截断。Laya 只预测 `evidence_score`、`trend_direction`、`hit_policy_signal`、`risk_alert` 四项；输出同时保存 3 位小数、1-5 尺度的 `evidence_raw_score` 与整数化 `evidence_score`。`is_hype` 已移除，过热预警改为纯量化统计：5 日研报量相对前 60 日均值放大 2 倍，同时 ETF 10 日涨幅或换手率分位达到阈值。针对性回归 `32 passed`，Ruff、格式、编译与差异检查通过；所有信号仍为 research-only。
- **confirmed (exploratory Laya health, research-only, supersedes pre-fix):** 使用上一轮同一批 `46` 个电池研报 ID 清除并重提取缓存后，PDF/Laya 审核 `46/46` 成功。`risk_alert=true` 从 `22/46（47.83%）` 降至 `20/46（43.48%）`，仅 `2` 篇翻转；原前 5 个风险样本中 `1` 篇翻转，不能称为大幅下降，且无人工金标，剩余 20 篇不能直接定义为误报。`evidence_raw_score` 最小 `2.679`、最大 `4.155`、中位 `3.143`、80% 分位 `3.434`，46 篇有 `44` 个不同三位小数值；整数分仍为 3 分 `38` 篇、4 分 `8` 篇。`trend_direction` 为恶化/持平/改善 `6/26/14`；5 篇独立双跑在连续分和离散字段上均完全一致 `5/5`。修正版产物位于 `reports/laya_report_health/2026-08-29_电池_risk_fix_20261128/`，旧版保留用于对照。
- **confirmed (implementation, verified, research-only):** 新增 `scripts/research_laya_t_bridge.py`，消费 Laya `t-signals` 报告并接入现有 `run_t_trading`。首次买入按 `base-buy-pct` 建立一次性底仓，卖出按 `sell-pct` 减当前持仓，其余观望；高不确定性/截断/缺失概率降级为观望，信号仍在下一可用单位净值日执行，止损止盈保持优先。T 相关回归 `134 passed`，Ruff 与差异检查通过。
- **confirmed (exploratory Laya-vs-baseline T, research-only):** 两只基金、2025-04-01..2025-09-30 校准期与 2025-10-01..2026-03-31 留出期中，固定每基金 `10%` 底仓、减仓 `30%`、成本 `20/50bp`；Laya 不确定性阈值 `0.63` 时，校准期 `+2.1674%` 对基线 `+1.4061%`，留出期 `-0.5349%` 对基线 `-1.9932%`。但 Laya 在 `484` 条日信号中卖点输出为 `0`，收益改善来自减少/延迟入场及现有止盈止损，不能视为独立卖出能力或已证明 Alpha。
- **pending:** 独立人工金标仍缺失；研报行业名称到 THS `881xxx`、再到行业基金池的 crosswalk 仍未统一。V1 的主动基金风控状态要求上游 `fund_state` 提供前三大重仓、最近 5 个共同交易日实际/估算收益和当前持仓盈亏；该内容目前不由本入口自行估算。复核通过前不得把模型结果写入正式研究输入或下游信号。
- **blocked:** 最近一次运行时核验返回 `BACKTEST_CREDIBILITY_BLOCKED`，复权净值来源尚未批准，`gate_unlock=false`、`production_allowed=false`。

## 2026-12-02 Gold Macro Decoupling

- **verified (research-only):** v2 冻结与归档见
  [归档报告](../工具与模板/技能迭代/归档/2026-12-02-gold-macro-decouple/归档报告.md)。
  训练 `2023-01-03..2024-12-31`，探索性回放 `2025-01-02..2026-11-27`；
  Laya+宏观/趋势累计 `5.10%`，仅宏观/趋势 `5.39%`，结论是 Laya 无增量。
  数据入口沿用 SGE、东方财富中美国债收益率及基金 NAV 对应的 AKShare 源，
  并新增 FRED `DFII10`、`DTWEXBGS`、`DEXCHUS`。同日研报不可见，T 收盘信号
  下一可用净值日执行；FRED 分别滞后 2/5/5 个工作日。归档核验覆盖源码、测试、
  原始数据、报告和 SHA-256。未提交、未推送、未改 Gate 或 `positions.db`。

## 2026-11-30 External Filter v1 Closure

- **confirmed (research-only closure):** `external_filter_v1` 结案。27 只 ETF、`2023-01-03..2026-11-27`、每组 200 次干预次数匹配安慰剂中，A 为原策略、B 为同频随机过滤、C 为卖方研报/Laya V2 外挂过滤；按年化收益，DCA 为 A/B 中位数/C=`-2.55%/-2.60%/-2.73%`，T 为 `0.14%/0.06%/-0.09%`。C 相对 B 的收益/Sharpe/回撤单尾 p 为 DCA `1.0000/0.9950/1.0000`、T `0.9900/0.9900/0.7214`，全部落在 `0.7214..1.0000`，即 C 组均未优于同频随机组，DCA 与 T 引擎的 C 组均差于 B。该结果证实卖方研报作为滞后共识，不适合作为 DCA/做 T 的自动化拦截阀。价格仍未复权且信号为回溯产物，Gate 保持关闭。[摘要](../reports/external_filter_v1/backtest_summary.md) · [指标](../reports/external_filter_v1/backtest_summary.json) · [SHA-256](../reports/external_filter_v1/SHA256SUMS) · [归档](../工具与模板/技能迭代/归档/2026-11-30-baseline-diagnosis-closure/归档报告.md)
- **superseded (decision):** `Laya V2 (epoch-03)` 曾降级为“人工投研阅读辅助工具”；
  2026-12-02 后已进一步退出当前研究路线。冻结 epoch-03 权重、金标和既有
  研究证据继续保留，仅用于历史复现；不改权重、Gate、生产状态或 `positions.db`。
- **verified (A baseline read-only diagnosis):** 新增 `scripts/diagnose_baseline_v1.py`，仅重放 A 组并生成 [基线诊断](../reports/external_filter_v1/baseline_diagnosis.md)。T 引擎 3.8987 年内共 `5,562` 次交易（买 `4,405`、卖 `1,157`），年均 `1,426.63` 次，卖出事件胜率 `89.27%`、盈亏比 `0.15`、FIFO 售出份额加权平均持仓 `77.7` 自然日、平均仓位 `2.32%`。DCA 分年收益/年内最大回撤为 2023 `-8.01%/-19.68%`、2024 `10.34%/-15.17%`、2025 `20.54%/-12.29%`、2026YTD `-26.10%/-34.16%`；最大拖累为通信 ETF，净盈亏贡献 `-8,844.26`。脚本内置复算与前次冻结 A 组指标一致性断言；Ruff、格式检查和脚本执行通过。

## 2026-08-31 Research Checkpoint

- **confirmed (research-only):** The ordinary OpenAI-compatible LLM lane now
  defaults to SiliconFlow `https://api.siliconflow.cn/v1` with
  `THUDM/GLM-4-9B-0414`; the red-head official-document lane remains separate,
  fixed to `gpt-5.6-luna` with `reasoning_effort=high` and the approved
  `ai-pixel.online` / `speed.ai-pixel.online` endpoints. No credential is
  stored in the repository or in research artifacts.
- **confirmed (research-only, bounded pilot):** The deterministic 50-document
  red-head pilot was attempted through the primary endpoint and the approved
  speed endpoint. The primary attempt produced `50` blocked pre-model failures;
  the speed/proxy attempt completed `21/50` and recorded `29` connection/502
  failures. A single direct no-proxy smoke test passed, then the remaining
  `29/29` failed IDs were retried once in a separate direct-transport lane.
- **confirmed (research-only):** The direct recovery completed `29/29` with
  `0` transport failures, `647` claims, and `2` evidence mismatches. The
  deterministic unique view combines the original successful records and
  recovery records into `50/50` completed documents and `1,075` claims
  (`1,065` observed); `48/50` selected records have `validation_ok=true`, and
  `2` remain in evidence/claim-contract review. The unique-view SHA-256 is
  `2e2b8ec30783402af09433c454e07a33989536865adbe2d96c0b45e4d92f09f`.
- **confirmed (research-only):** Zero-LLM derived processing produced `1,065`
  derived claim records and `235` target-dictionary matches (`22.2%` after
  actor exclusion). The pilot review queue contains `50` records, with
  `48` target-normalization reviews and `2` evidence-binding/claim-contract
  reviews; `signal_promotion_eligible=0`.
- **confirmed (implementation, research-only):** The pilot artifacts,
  recovery attempts, unique view, conflicts, derived features, target
  normalization, and review queue are persisted under dataset
  `policy_factor_expansion_20260831_pilot50`. The latest coherent resolver
  returns `16` views; both import rounds are closed, `verify()` returns no
  errors, and all round/view permission flags remain research-only with Gate
  unlock and production disabled. The store totals after import are `50`
  rounds, `2,666` raw objects, `3,956` observations, `27,853` facts, and
  `4,768` views.
- **transport finding:** Python used `ALL_PROXY=127.0.0.1:7897`, WinHTTP was
  direct, and Git had no configured proxy. The explicit `httpx` direct client
  removed the observed connection/502 failure pattern for the recovery lane;
  it does not establish source approval, historical signal availability,
  policy semantic correctness, factor eligibility, or a Gate change.
- **decision:** The pilot gate remains `pause_expansion`; the remaining
  candidates are not being sent to Luna. No policy factor, signal, backtest,
  factor registration, source approval, or production action was created.
- **confirmed (research-only, zero LLM/network):** The clean candidate-only
  pilot was pushed through the local construction chain: `12` event rows and
  `12` target-day rows produced `6` factor rows across `2` THS codes; the
  standard `min_periods=12` IC gate correctly returned `0/6` valid periods for
  1/5/20-day horizons. The fund proxy produced `163` fund-factor rows for
  `39` funds and `423` legacy-NAV observations; all formal/OOS eligibility
  blockers remain explicit.
- **confirmed (implementation):** The same panel, fund proxy, and return
  artifacts replayed successfully with `--offline --dataset-id
  policy_factor_expansion_20260831_pilot50`. The panel, observation, and IC
  JSONL hashes matched the online-local run exactly, proving that later
  research can use persisted views without re-fetching or loading `tmp`
  inputs.
- **confirmed (implementation):** Research-factor output lineage now records
  `mode`, `signal_mode`, `min_cross_section`, and `min_periods`; attempting to
  reuse the old pilot directory with a different `min_periods` is rejected and
  requires a new output directory. Persisted views now carry a deterministic
  `view_round_id` and round suffix, so derived views may depend on multiple
  acquisition rounds while coherent view-set resolution still succeeds.
- **updated store totals after the pilot panel/fund import:** `52` rounds,
  `2,683` raw objects, `4,107` observations, `28,288` facts, and `5,086`
  views; `verify()` remains empty. The pilot dataset exposes coherent sets of
  `16` expansion, `4` event-panel, `5` factor, `4` fund-applicability, `4`
  fund-return, `90` industry, and `39` fund-NAV views.
- **confirmed (research-only, zero LLM/network):** The deterministic
  candidate-only mapping extension generated `217` target/subset relations
  and `350` THS candidate relations from the existing subset routing map. Its
  independent pilot panel contains `56` events, `54` target-days, `66` factor
  rows, `31` signal dates, and `12` THS codes. No target_id was assigned and
  no mapping was formally approved.
- **confirmed (research-only):** The v4 candidate route reaches the fund
  diagnostic layer with `77` static-pool proxy funds, `978` fund factor rows,
  and `2,639` observations. At the fixed `min_cross_section=8` and
  `min_periods=12`, fund 1/5/20-day cross-sectional IC has `31/31/29` valid
  periods and independent windows have `25/21/16` periods, but mean IC is
  negative. Row-pooled Spearman is positive while date-equal-weighted IC is
  negative, so the result is treated as a confounding/weighting diagnostic,
  not alpha or factor promotion evidence.
- **confirmed (implementation):** The v4 scope panel, factor, fund proxy,
  and fund-return artifacts are persisted as dataset
  `policy_factor_scope_20260831_pilot50_v4`; all seven offline view groups
  resolve coherently and the deterministic JSONL outputs match their local
  runs by SHA-256. Store totals are now `54` rounds, `2,701` raw objects,
  `4,296` observations, `28,837` facts, and `5,275` views; `verify()` remains
  empty.
- **confirmed (implementation):** Explicit factor-panel runs of fund-return
  research now use the explicitly supplied local NAV directory rather than
  accidentally requiring an incomplete NAV set from the default dataset; its
  output lineage records `min_cross_section` and `min_periods` and rejects
  threshold changes in-place.
- **confirmed (implementation, research-only):** The event-panel construction
  now admits claims at claim level: a document with one bad claim no longer
  discards its other `observed` claims with exact-bound evidence; the bad claim
  remains excluded and stays in review. The claim-level scope rerun produced
  `57` events, `55` target-days, `67` factor rows, `32` signal dates, `77`
  funds, and `2,690` fund observations.
- **confirmed (research-only):** The claim-level fund result has valid
  cross-sectional IC periods `32/32/30` for 1/5/20 days and independent
  windows `26/21/16`, but pooled Spearman and date-equal-weighted IC have
  opposite signs at all three horizons. The new explicit blocker is
  `pooled_vs_cross_section_direction_conflict`; the result is not promoted.
- **updated store totals after the claim-level rerun:** `56` rounds, `2,720`
  raw objects, `4,330` observations, `28,907` facts, and `5,481` views;
  `verify()` remains empty. The claim-level dataset remains
  `policy_factor_scope_20260831_pilot50_v4_claimlevel` and its factor/fund
  return JSONL outputs replay identically offline.
- **confirmed (research-only, zero LLM/network):** A full `403`-document
  clean-corpus run using the candidate-only subset routing generated `196`
  events, `104` signal dates, `267` industry factor rows, and `15` THS codes.
  Industry IC had only `6` valid periods at each 1/5/20-day horizon, while
  the replicated fund layer showed `101/101/101` valid periods. This gap is
  a data-shape warning, not evidence of factor quality.
- **confirmed (research-only):** The industry-cluster control averages fund
  excess returns within each `(event_date, THS code)` cluster and then gives
  each cluster one weight. It found `264` clusters over `104` dates, but only
  `11` dates met the five-active-cluster floor; 1/5/20-day IC therefore had
  `11/11/11` valid periods and independent windows were also insufficient.
  The control is persisted under
  `policy_factor_full403_scope_20260831_v4_claimlevel`; its period hash is
  `a923821f986ea8e5de848137c509cb5208b8dbd6c8ce9d3f30def82a5a680b66`.
- **confirmed (implementation):** The cluster-control periods, summary, and
  manifest can be resolved as three coherent offline views; the full403
  dataset now has `59` rounds, `2,740` raw objects, `4,523` observations,
  `29,464` facts, and `5,674` views, including `78` coherent fund-NAV views,
  with an empty store `verify()` result.
- **confirmed (research-only):** A same-date inactive-industry event-study
  control was run on the full403 candidate panel using date-level clustering
  and deterministic bootstrap intervals. It retained `44` comparable event
  dates; active-minus-control abnormal return was approximately `-0.033%`,
  `-0.208%`, and `-0.010%` at 1/5/20 days, with all full-sample bootstrap
  intervals crossing zero. The non-overlapping 20-day control had only `6`
  dates, and the 60/20/20 descriptive split was not stable enough to promote.
  The event-study result is persisted under
  `policy_factor_full403_scope_20260831_v4_claimlevel_v2` and remains
  candidate-only.
- **updated store totals after event-study persistence:** `62` rounds, `2,753`
  raw objects, `4,546` observations, `29,509` facts, and `5,870` views;
  `verify()` remains empty.
- **method correction (research-only):** The event-study bootstrap p-values
  were found to have used an empirical-resampling distribution centered on the
  observed mean. The event-study implementation now keeps percentile
  confidence intervals but computes the two-sided p-value from an explicit
  event-date Rademacher sign-flip null. The corrected full403 result is a new
  append-only view; its 1/5/20-day p-values are approximately `0.752/0.411/0.979`.
- **updated store totals after the corrected event-study view:** `63` rounds,
  `2,755` raw objects, `4,549` observations, `29,514` facts, and `5,873`
  views; `verify()` remains empty.
- **method correction (research-only):** Event-study treatment now includes
  only non-zero signal industries; zero-valued mapped rows are controls rather
  than treated observations. A strict pre-event placebo window was added to
  the v2 contract. The full403 post-event treatment effect is approximately
  `-0.011%/-0.163%/-0.068%` at 1/5/20 days (42 dates each), while the pre-event
  20-day effect is approximately `-0.686%` over 38 dates (sign-flip
  `p≈0.102`); train/validation/holdout directions are not stable.
- **updated store totals after the v2 event-study view:** `64` rounds, `2,758`
  raw objects, `4,552` observations, `29,519` facts, and `5,876` views;
  `verify()` remains empty. The latest event-study summary uses
  `event_date_rademacher_sign_flip` for its null p-values.
- **confirmed (research-only, zero LLM/network):** The persisted union corpus
  (`422` records, `4,094` observed claims, `2021-12-16..2025-07-30`) was
  replayed with the candidate-only v4 routing. It produced `228` events,
  `208` target-days, `307` factor rows, `122` signal dates, and `16` THS
  codes. The fund layer has `78` proxy funds and `7,974` observations; its
  independent 1/5/20-day IC means are approximately `-0.0418/-0.0294/+0.0091`
  over `87/56/30` valid periods. The same-date event-study treatment effects
  are approximately `+0.108%/-0.111%/-0.339%` at 1/5/20 days, with no
  promotion decision.
- **confirmed (implementation):** The union scope factor, fund, cluster, and
  event-study outputs are persisted under
  `policy_factor_union_scope_20260831_v4`; all nine core JSONL outputs replay
  with identical hashes from `--offline --dataset-id`. The latest store
  totals are `68` rounds, `2,782` raw objects, `4,748` observations, `30,081`
  facts, and `6,072` views; `verify()` remains empty.
- **confirmed (implementation):** Event-study and cluster-control output
  directories now refuse in-place replacement when input hashes or research
  parameters differ; the manifest records those parameters. The latest union
  scope control views were regenerated under this guard and replayed offline
  with identical period hashes. Store totals after the guarded views are `70`
  rounds, `2,784` raw objects, `4,754` observations, `30,091` facts, and
  `6,078` views; `verify()` remains empty.
- **confirmed (research-only, 2026-08-31):** The local AKShare snapshot
  documents `index_hist_sw(symbol, period)` and its 31 first-level SW codes.
  A bounded direct-transport comparison fetched all 31 codes successfully;
  the common calendar contains `1,136` dates from `2021-12-13` through
  `2026-08-28`. The raw responses and normalized close panel are persisted
  outside the repository at `D:\\tmp\\policy_sw_history_20260831_r01`,
  round `swsresearch-index-hist-20260831-26436217e368aedf`, with 31 objects,
  31 observations, 93 coverage facts, two views, and an empty `verify()`.
  The input manifest hash is
  `26436217e368aedf1bc380f552cb779c00c1574a00232792be26b34a96604957` and
  the close-panel hash is
  `edd21b3b49b19c9a19456d8b8aa4dce5332537d3b9cecc77f8d4e7a2e35a1ea6`.
- **confirmed (research-only, comparison-only):** Joining the persisted
  union factor panel to only unambiguous event-declared SW first-level names
  produced `153` coarse rows from `307` factor rows, excluding `2` ambiguous
  rows. The coarse same-date control has `119` event dates; 1/5/20-day
  treatment effects are approximately `-0.097%/-0.449%/-0.586%`, with
  sign-flip p-values `0.309/0.013/0.107`. Walk-forward directions and the
  1/20-day results are not stable, and the signal remains retrospective with
  unapproved mapping and return-source semantics. This is a candidate risk
  signal/robustness comparison only, not factor alpha or promotion evidence.
- **confirmed (implementation):** Event-study loading now permits an explicit
  mixed-calendar path, and `build_event_study()` aligns asset windows and the
  equal-weight benchmark to the common complete calendar without forward fill;
  the factor IC lane retains its strict same-calendar contract. The two new
  calendar regression tests and the five-file focused suite pass (`25` tests);
  the existing union event-study period and summary hashes remain identical.
- **confirmed (implementation):** The申万一级 robustness lane is now a
  reusable offline entrypoint at `scripts/research_policy_sw_comparison.py`.
  It resolves the persisted SW close panel and policy union views by dataset
  ID, writes only under `tmp`, records input/output hashes, rejects changed
  lineage in an existing output directory, and keeps
  `comparison_only=true/network_calls=0`. Its focused tests plus the existing
  policy/persistence suite pass (`35` tests), and the real persisted run
  produced `153` coarse rows, `119` event dates, and the same period
  fingerprint `548c65365cfb1c6b08e0fb1743bd1a93d3e8c94639c0c35ce6c9912c96dc10bc`.
- **confirmed (research-only, comparison-only):** A separate month-end
  rolling lane at `scripts/research_policy_monthly_factor.py` now replays the
  persisted SW panel and union factor views with zero network/LLM calls. With
  a fixed 12-month lookback and five-active-code floor it produces 270 signal
  rows over 55 signal months. The 1/3/6-month all-period IC means are
  approximately `0.0108/-0.0362/-0.0595`, while independent valid periods are
  `17/8/5`; chronological descriptive folds have only 6 valid periods each.
  The output is `D:\\tmp\\policy_monthly_factor_20260831_r01`, with signal
  panel hash `d6b5c32a819ae055f56571413a1d9ce4c0262d37852862eecb2eb707a1261ef1`
  and IC-period hash
  `441a713261245184d9106e33cd175574d91f68d7e119d5156cf5583e191e32e9`.
  It remains comparison-only: insufficient independent/OOS windows,
  retrospective signal timing, unapproved mapping, and unapproved return
  semantics keep `factor_ready=false` and all production permissions false.
- **confirmed (research-only, bounded transport):** The known THS line-v4
  history route was harvested for exactly 16 policy-mapped codes and years
  2021/2022. All `32/32` target-year requests succeeded; the round is
  `ths-industry-history-20260831-22a1369fecd3bd35`, with `32` raw objects,
  `32` observations, `128` coverage facts, and two research-only views under
  `D:\\tmp\\ths_industry_history_20260831_r01`. The normalized panel has
  `7,760` rows from `2021-01-04` through `2022-12-30`, and its hash is
  `234f167fcce66bd8f22f96301a3a0b314cc0b6c98072668772808fd7fb7402cb`.
  The same round replayed with `--offline` and `network_calls=0`; both store
  integrity checks are empty.
- **confirmed (research-only, zero network):**
  `scripts/prepare_ths_extended_research.py` joined that panel with the
  existing persisted 2023+ views for the 16 mapped codes. The extended input
  set has `1,361` common rows per code from `2021-01-04` through `2026-08-14`,
  with input manifest hash
  `784157350c70520eaf47b0f631d48d593779d367a8a66f20b12aff0c24a73c5d`.
  Re-running the main candidate factor on this 16-code scope makes all `122`
  signal dates return-compatible, but at min active=5 only `11` periods are
  valid, independent periods are `5/2/0` for 1/5/20 days, and every
  chronological fold remains below the 12-period threshold. The result is
  still post-hoc and not a formal factor.
- **confirmed (implementation/research-only):** The union timestamp audit was
  corrected to accept repeated `--snapshot-dataset-id` values and merge
  immutable snapshot manifests with conflict/duplicate rejection. Auditing
  `policy_factor_union_scope_20260831_v4` against both
  `official_policy_snapshots_20260830_r01` and
  `official_policy_5y_snapshots_20260830_r01` resolves all `422` records to the
  available snapshot set: `258` page publication-date matches, `164` pages
  with no parsed publication date, and `0` mismatches. The report is
  `D:\\tmp\\policy_signal_timestamp_audit_20260831_merged_cli\\timestamp_audit.json`
  with SHA-256
  `33baa8b859b82ef9e64b6e41aa2498b90bf8a4c68f0beb4c5ce793e1cb32000c`.
  This fixes snapshot selection only; retrospective retrieval remains
  insufficient to prove historical signal availability.
- **confirmed (research-only, zero network):** Monthly signal sensitivity on
  the same persisted inputs was run with a fixed 24-month lookback. The
  1/3/6-month all-period IC means were approximately
  `-0.0017/-0.0257/-0.0258`, with independent means
  `+0.0019/-0.0401/-0.0620` over `25/12/7` valid periods; the 6-month
  independent lane remains below the 12-period requirement. This changes the
  magnitude but does not establish stable OOS behavior; the comparison is
  archived at `D:\\tmp\\policy_monthly_factor_20260831_r24`.
- **confirmed (research-only, zero network):** Two formula controls were run
  on the 16-code extended scope without changing the document/event sample:
  claim-count normalization (`signed_strength_sum / scored_claim_relation_count`)
  and per-date cross-sectional slope. The normalized signal has independent
  1/5/20-day IC means approximately `0.0577/0.0419/0.0988` over `29/23/10`
  periods (20-day still insufficient); the min-active=5 version has only
  `5/2/0` independent valid periods. The slope diagnostic has independent
  means approximately `0.000812/0.002692/0.008525` over `41/31/18` dates,
  with no stable statistical/OOS confirmation. The claim-mean input is
  `D:\\tmp\\policy_claim_mean_20260831_r01\\events.claim_mean.jsonl`,
  hash `10df3a92853700d65a8b95ac23f17ea0e73d2b95a8c40701545b82a41cadc2ba`.
- **confirmed (implementation):** Final current-state verification passed:
  the focused policy/persistence/audit suite is `50 passed`, all affected
  scripts compile, the main persistent store remains
  `70/2,784/4,754/30,091/6,078` (rounds/raw objects/observations/facts/views),
  and `verify()` is empty. The union factor summary still reports
  `factor_ready=false`, `factor_registration=false`, `selection_eligible=false`,
  `gate_unlock=false`, and `production_allowed=false`.
- **decision:** The SW comparison remains separate from the THS main lane and
  is not promoted, registered, used to unlock a Gate, or used for production.

## Current Snapshot (2026-08-30)

- **supersedes the earlier persistence counts (implementation, research-only, 2026-08-30):**
  the active union lane is explicitly selected as dataset
  `policy_factor_union_20260830_r01`; the persistent store currently contains
  `48` rounds, `2,650` content-addressed raw objects, `3,926` observations,
  `27,777` facts, and `4,738` views, with `verify()` returning no errors. The
  resolver rejects ambiguous unqualified view versions and the research
  entrypoints support `--offline --dataset-id`; old views remain append-only.
- **confirmed (research-only, 2026-08-30):** the policy event-impulse lane was
  re-evaluated with a minimum of five active industries for a cross-sectional
  IC. Its `1/5/20` day IC periods are all invalid because the event signal is
  too sparse. A separate `trailing_decay` lane was tested at `10/5`, `20/10`,
  `60/20`, and `120/30`; none has enough independent 20-day periods, so it is
  archived under dataset `policy_factor_decay_20260830_r01` as a comparison,
  not a registered factor.
- **confirmed (research-only):**
  `scripts/audit_policy_factor_research.py` passes structural persistence
  checks for both datasets. The current local AKShare documentation records
  `fund_portfolio_hold_em` as a fund-code/year quarterly holdings endpoint but
  provides no historical public-availability timestamp; current classification
  exposures are only at `2026-06-30`. Historical fund membership therefore
  remains unproven.
- **confirmed (implementation, research-only, 2026-08-30):**
  `scripts/persist_official_policy_snapshots.py` archived all `546` local
  official snapshot manifest records (`545` distinct raw paths) into three
  source-specific rounds plus one manifest round. The archive contains `546`
  snapshot views and one manifest view; a second run was idempotent, store
  integrity remained clean, and `official_evidence=false` was preserved.
- **confirmed (implementation, research-only, 2026-08-30):** the five-year
  frozen snapshot manifest was separately archived as dataset
  `official_policy_5y_snapshots_20260830_r01`: `2,167` records, `2,166`
  distinct raw paths, three source rounds and one manifest round. The
  persisted timestamp audit resolves the union records without `tmp` and
  finds `258` page `PubDate` matches, `0` mismatches, and `164` pages without
  a parseable publication date; historical signal availability remains false.
- **confirmed (research-only, 2026-08-30):** a separate alias-mapping lane
  enabled only the existing local trailing Chinese industry-level suffix alias
  (for example, `动物保健Ⅱ → 881103`) and remained candidate-only. It added
  `9` factor rows and `5` dates (`154/111` versus `145/106`), but strict active
  cross-sectional IC still had `0` valid periods; the lane is archived as
  `policy_factor_alias_20260830_r01` and is not the active dataset.

- **confirmed (implementation, research-only, 2026-08-30):** 政策研究已接入本地持久化层
  `data/research/persistent_store`：`core/local_research_store.py` 以内容寻址对象保存字节，
  SQLite 目录保存轮次、字段、哈希、解析 fact 和不可变 research view；新增
  `core/policy_persistence.py`、`scripts/persist_policy_research.py`，重复导入按内容哈希幂等，
  新版本不覆盖旧 view。当前实际导入后 store 为 `21` 个 round、`438` 个去重对象、`445` 个
  observations、`1,224` 个 facts、`440` 个 views，`verify()` 无错误；政策/行业来源仍未获批，
  `research_only=true`、`production_allowed=false`、`gate_unlock=false` 不变。
- **confirmed (implementation, research-only, 2026-08-30):** v7 与 v8 的独立本地政策结果已在
  `tmp/policy_factor_union_20260830_r01` 做只读 union：v8 clean `403` 条、v7 clean `19` 条，
  合计 `422` 条记录、`4,094` 条 observed claims，时间覆盖 `2021-12-16..2025-07-30`；
  生成 `560` 条 candidate-only target-subset mapping，其中 `389` 条带本地 THS 候选。v7/v8
  候选文档无重叠，union 只使用已有 LLM/派生结果，`llm_calls=0`、`network_calls=0`，未分配
  `target_id`、未改变旧输入。
- **confirmed (research-only, 2026-08-30):** union 面板生成 `228` 个事件、`208` 个 target-day、
  `685` 条 included claims；post-hoc 行业研究生成 `145` 个因子行、`106` 个日期、`8` 个 THS 代码，
  可与行情对齐 `68` 行 / `49` 个日期。20 日非重叠事件窗为 `19` 个候选日期、`18` 个有效 IC
  期；但主动行业中位数仍为 `1`，历史 signal availability 仍全部未证明，因此结果保持
  `factor_ready=false`、`formal_ic_oos_run=false`、`production_allowed=false`。
- **confirmed (implementation, research-only, 2026-08-30):** 新增
  `scripts/research_policy_fund_applicability.py`，把最新政策因子通过
  `factor-fund-scope-v1` 接到当前静态行业基金池；生成 `3,787` 条基金-行业关系、`3,167` 条
  基金-日期候选值、覆盖 `56` 只基金。多行业基金按 active industry component 等权平均，
  空池的 `7` 个行业保持 unknown，不广播到全市场；输出明确为
  `historical_membership_available=false`、`fund_factor_built=true` 但
  `formal_fund_validation_run=false`，已与基金池和其他政策产物一起持久化。
- **confirmed (implementation, research-only, 2026-08-30):** 新增
  `scripts/research_policy_fund_returns.py`，在不混用 `unit_nav`/`acc_nav`、不填充缺失日期的
  前提下，对 56 只静态基金做降级 post-hoc 事件关联；每个期限有 `2,216` 条基金事件观测，
  1/5/20 日 pooled excess Spearman 分别约 `-0.179/-0.154/-0.047`，独立事件窗截面 IC
  分别约 `-0.106/-0.061/+0.000`。该车道固定使用 `nav` 列并标为
  `legacy_nav_unverified_research_only`，NAV 已持久化为 `56` 个 fund view；结果不构成总回报、
  Alpha 或正式回测，`formal_fund_validation_run=false`、`factor_ready=false` 保持不变。
- **confirmed (preparation-only, research-only, 2026-08-30):**
  `scripts/prepare_policy_factor_expansion.py` 对本地官方候选做差集审计：468 篇候选中排除
  已有 v7 的 20 篇和 v8 的 500 篇后，剩余 `448` 篇（2024-01-05..2026-08-03），本地快照
  覆盖 `448/448`。清单固定 `gpt-5.6-luna`、`official-policy-policy-claim-v7`、
  `reasoning_effort=high`，但本轮 `llm_calls=0`、`network_calls=0`；实际 LLM 扩样仍需在启动前
  单独通知和确认，不能把 preparation manifest 当作提取结果。
- **confirmed (implementation, research-only, 2026-08-30):** `scripts/build_policy_event_factor_panel.py`
  和 `scripts/research_policy_factor.py` 默认优先解析持久化 view；当前研究运行实际使用
  持久化政策事件和 `90` 个行业行情 view，不再依赖 `tmp` 输入或重新获取数据。`tmp` 只保留
  工作输出，需用 `scripts/persist_policy_research.py` 归档到 store；持久化不代表历史信号
  可见性、收益来源或因子资格已通过。

- **confirmed (implementation, research-only, 2026-08-30):** 修复政策事件面板把
  `snapshot.retrieved_at`（回溯抓取时间）伪装成历史 `signal_available_at` 的缺陷；只有
  白名单历史来源同时具备 `availability_verified=true` 和非空 `availability_evidence` 才能
  进入正式时间序列，其余明确标为 `retrospective_retrieval_only` 或 `unverified_source`。
  新版面板 `tmp/policy_5y_backfill_20260827_r01/policy_event_factor_panel_20260830_r02`
  生成 `196` 个事件、`176` 个 target-day、`559` 条 claims / `596` 条 relations；事件、日面板、
  汇总输出哈希分别为 `16c9f45ba4173925d5fede08ec6ad6aa41d4bd725cdf40076cde118cae7f08f6`、
  `33200720379db14a5ab98bfdcab03c2c59a29c811c86be5e0adf30a03a0e45cd`、
  `309121b9d9fa7893a15e50950e582ffd7bf5404f77b50e23183c3f7ae763225c`；当前 `196/196`
  仍为回溯提取，历史信号可见性未证明。
- **confirmed (implementation, research-only, 2026-08-30):** 新增
  `scripts/research_policy_factor.py`，以明确标注的 post-hoc 车道把候选事件分配到显式 THS
  行业代码，并按业内常用的严格发布日期后下一交易日、等权行业基准超额收益、逐事件日截面
  Spearman IC、非重叠事件窗和时间序列 60/20/20 描述切分生成
  `tmp/policy_factor_research_20260830_r01`。产物为 `123` 个因子行、`91` 个日期、`7` 个代码，
  与行情可对齐的为 `46` 行 / `34` 日期；研究结果不等同正式回测，factor 仍为
  `factor_ready=false`、`formal_ic_oos_run=false`。因子面板、事件观测、逐期 IC、汇总输出哈希
  分别为 `1749e87595a5e6a3a937847956a14b23e904588496b3e72c2a6ad977bf53b8b3`、
  `b3ac235d4e7a55106722501db5b385ab6201dfc7450dc72364d3fa80a5cab9b7`、
  `667bacffdca27e5258a19bfe58e14f1112eb5f0f7ff305a71876f06f52b5c909`、
  `b826c8a9c2c858e273c952f185476e502fa189d85aed01aa602d09623f7a5a9d`；连续重跑哈希一致。
- **confirmed (research-only boundary, 2026-08-30):** 当前 1/5/20 日截面 IC 的主动行业中位数
  仅为 `1`，20 日非重叠事件窗只有 `6` 个候选日期、`5` 个有效期，故新增稀疏信号和独立事件窗
  阻塞标记；所有结果均保持 `research_only=true`、`official_evidence=false`、
  `production_allowed=false`、`gate_unlock=false`，未注册因子。

- **confirmed (research-only, 2026-08-30):** historical as-of 基金池试点已按固定
  `100` 只、`15` 个 as-of 截点、`90` 个行业生成独立零证据基线
  `tmp/fund_pool_asof_pilot_20260830_r01`；当前披露数和历史映射数均为 `0`，
  `historical_membership_proven=false`，所有输出保持 `research_only=true`、
  `gate_unlock=false`、`production_allowed=false`。下一步仍需冻结具体官方域名、证据类型、
  保留方式和轮次后，才能进行有界证据采集；不得把当前快照或静态 THS 映射升级为历史证据。
- **confirmed (implementation, 2026-08-30):** 修复
  `scripts/research_fund_pool_asof.py` 直接脚本路径启动时的仓库根目录导入问题；模块入口和
  直接入口均已成功生成同口径试点产物。
- **confirmed (research-only diagnostic, 2026-08-30):** 对 `data/factor/daily/2026-01-*.json`
  的 31 天审计确认：实际 `data/news/raw` 输入共 23 条，因子明细仅保留 9 条政策项
  （`4` 条 `confirmed_real`、`4` 条 `confirmed_fake`、`1` 条 `crossval_rejected`），另有 31 条
  历史“研报聚合”伪项；声明的 `item_count` 合计 54，明细数组合计 40，存在历史写出契约/版本漂移。
  旧研报聚合公式用 `data/reports/stock_signals.csv` 可复现每天注入的 `1.09`，且历史函数忽略
  `target_date`；当前代码已隔离该来源，但旧 JSON 未覆盖。另确认 `data/raw/signal/cctv` 有 20 天、
  284 条原始候选，而实际 `data/news/raw` 在相同日期仅接入 16 条；`backfill_news.py` 只填缺失日期，
  不覆盖已有文件，因此两层不能自动互换。分类真伪、五维缺失和目标映射缺失仍不据此下有效性结论。
- **confirmed (implementation, research-only, 2026-08-30):** `tools/policy_mine.py::aggregate_daily`
  已将 `neutral`/`中性` 的非零分数改为 0；聚焦测试 `29 passed, 1 skipped`，Python 编译和 diff
  检查通过。对现有 1 月文件只做内存重算：1 月 27/30 的政策聚合从 `7/4.9` 变为 `0/0`，路由仍为
  4 条日期-主题信号；原始层和旧因子文件均未修改。该修复不代表因子可信、不注册、不进入收益验证。
- **confirmed (research-only, 2026-08-30):** 已完成基于现有因子明细的确定性聚合重算，产物为
  `tmp/policy_daily_aggregate_replay_20260830_r01/aggregate_replay.json` 和 `manifest.json`；
  manifest SHA-256=`f4d53b2ad2bd68f5cf39437b1dd9b1ee92fbeb0f7fb268771bd3fe0c9816d3bf`，replay
  SHA-256=`c9cf26cb8d917fe4295611b3fea0265f3ef2676241c6f13affc01b1714716a0e`。31 天旧总分/综合分
  合计 `62.79/36.56`，按当前聚合规则为 `15.00/9.90`；输入仅使用已持久化明细，未使用 CCTV 候选，
  未覆盖旧 JSON，产物保持 `research_only=true`、`no_network=true`。
- **decision (research-only, 2026-08-30):** 评分分两层处理：日聚合重算已完成并仅作诊断，不能补回
  缺失条目或替代旧 JSON；LLM 真伪分类和五维评分暂不重跑，须先冻结 `data/news/raw` 与
  `data/raw/signal/cctv` 的输入边界、提示词/模型/provider 和输出契约，之后也只能隔离产出。
- **next step (P0 continuation):** 先评审两套输入源的边界和 14 条明细缺失，再决定是否在隔离目录
  重跑 LLM；不得自动把 CCTV 候选升级为政策输入、据此判定分类正确性、做回测或解锁 Gate。
- **authorization boundary (research-only, 2026-08-30):** 用户允许继续推进有界输入对账、缺失分析和
  隔离研究准备；LLM 重跑仍须在实际启动前通知用户，说明固定输入范围、provider/model/prompt、输出目录
  和风险。本授权不允许覆盖旧 JSON、自动合并 CCTV 候选、做回测、因子注册或解锁 Gate。
- **confirmed (research-only reuse, 2026-08-30):** 410 条红头门槛通过样本均已覆盖于
  `tmp/policy_5y_backfill_20260827_r01/batch_500/official_policy_gpt56_luna.v8.batch500.unique.jsonl`
  的既有 500 条 LLM 唯一结果中，无需重跑 LLM。红头子集包含 `3,989` 条 claims；按当前
  `validation_ok=true` 且 `evidence_mismatch_count=0` 的门槛，`403` 条可进入后续离线审计，
  `7` 条（77 条 claims）保留在 review queue。现有 `11` 条 invalid、`13` 条 evidence mismatch
  和 45 组重复冲突继续保留，不能静默视为已解决；target normalization、derived features、关系
  和因子层只能在该 review 边界内以 research-only 方式继续，不得据此注册或做收益验证。
- **confirmed (research-only reuse, 2026-08-30):** 已生成红头复用包
  `tmp/policy_5y_backfill_20260827_r01/red_head_reuse_20260830_r01`，并对 403 条 clean 记录完成
  无 LLM 的 `derived-features-v5` 与 `target-normalization-v2` 离线分层；离线层 manifest
  SHA-256=`6aade8b6c7deb607bbfbe6d1f536fe1104489c397140c955e0e5d6b5b4ee8480`。derived 层为
  `3,907` 条 claim records、`403` 个文档；target normalization 脚本报告命中 `676` 条、未匹配
  `2,858` 条、报告覆盖率 `19.1%`，其中包含 `41` 条 actor 的词典命中，不能当作可投资行业覆盖。
  7 条 review 记录不进入该 clean 层；输出均保持
  `research_only=true`、`llm_calls=0`、`network_calls=0`、未注册因子、未做收益验证。
- **confirmed (research-only diagnostic):** 7 条 review 的证据定位审计为 87 个原始证据片段，
  其中 76 个可唯一精确匹配、2 个多处匹配、9 个原文未找到；只生成候选定位和 review 信息，
  未自动修复。当前主要缺口是 review 闭合和 target 映射覆盖，不是 LLM 结果缺失；现有 LLM 结果
  不重跑，除非出现新原文、受影响结果缺失/错误或模型/提示词/输出契约变化。
- **confirmed (research-only diagnostic, 2026-08-30):** `target_gap_triage_20260830_r01`
  对 3,907 条 observed claims 做了只读目标分层，现有词典的非主体命中为 `635/3,534`
  （有效覆盖 `18.0%`），非主体未匹配 `2,899`；诊断类别为主体/行政 `373+611`、地区/行政
  `558`、可投资行业/产品候选 `334`、项目/范围 `325`、暂无法判断 `1,071`。该分层只是
  mapping v3 的候选缺口清单，不是正式映射或因子资格；triage manifest SHA-256=
  `6dca7aabcd052d60e9b1bd5d12531c0f4d2b7033ded67ecdd9f9a3559c4fff77`。
- **confirmed (implementation, research-only, 2026-08-30):** 修正
  `scripts/normalize_policy_targets.py::compute_stats`，覆盖率统计不再把 actor 的词典命中计入
  行业匹配；新增回归测试 `13 passed`。在不改变 v2 词典和匹配规则的前提下，隔离生成
  `target_normalization_v2_1_manifest.json`（SHA-256=`ae0dbf31ce86c7730b1e25a788bf1e08dcc65d820a13f97e3d1294ef1ab5ff41`），
  正确口径为非主体命中 `635/3,534`、未匹配 `2,899`、覆盖 `18.0%`；旧 v2 产物保留不覆盖。
- **confirmed (implementation, research-only, 2026-08-30):** 已在上述结果上生成严格
  `target_only` 复核层 `target_normalization_v2_2_target_only_manifest.json`，仅允许
  `target_raw` 的直接高置信命中，排除 actor、action/instrument 的间接命中。结果为
  `559/3,534` 个非主体 claims 命中、`2,975` 个未匹配、有效覆盖率 `15.8%`；输出哈希为
  normalization=`6f0db66838c5c64902c3ba5bbaf4335d6881f6b9da338573559c4a37d00f04b1`、
  stats=`94db48927fab02aa91360d11b43d9589b4913a97ab8cf9521db6bb0af7450ce3`。该层仍是
  `diagnostic_not_factor_ready`：不得据此自动接纳 mapping v3、生成因子、做收益/IC 验证或
  解锁 Gate；后续只可在获得相应研究权限后，以显式高置信映射构造候选面板，其余目标保持 unknown。
- **confirmed (implementation, research-only, 2026-08-30):** 已用 v2.2 严格结果生成
  `target_gap_triage_20260830_r02`：3,907 条 observed claims 全量对账，直接非主体映射
  `559/3,534`，将旧的 76 条上下文间接命中单独标为 `unmapped_after_target_only`；生成
  `451` 条唯一 mapping v3 candidate 关系（596 条 claim-relation），其中 310 条能在已有
  本地 THS 定义快照中找到名称/代码候选。候选均保留 claim、doc、source record、source
  manifest、发布日和生效日链路，但全部为 `candidate_only`，未分配 `target_id`、未修改词典、
  未注册因子。triage=`8dafe570b8774d932e07357777c8b47c89dda0bc4124cf2616c6bf32ff1ddec6`，
  candidates=`fc45afc3930848332dd2bb5a051dda96d5b5d5c0d7f48cb492ebc94a00692990`，
  summary=`8e57b8cbed91de615e193e9d609da56ddae97e19ed09857b35e6d5f26557a343`，manifest=
  `4f39416d8c4f308a6ed2deb84e660cf5c9c8a7d674afe50b4b84529dfe61b43e`。本轮脚本为
  `scripts/triage_policy_target_gaps.py`，`llm_calls=0`、`network_calls=0`，仍为
  `diagnostic_not_factor_ready`，不得据此做 IC/OOS 或 Gate 操作。
- **confirmed (implementation, research-only, 2026-08-30):** 已搭建并运行事件级政策候选
  面板框架 `scripts/build_policy_event_factor_panel.py`，输入只接 clean 记录、严格
  `target_only v2.2` normalization、candidate-only mapping 和既有 derived features；纳入
  `559` 个 claims、`596` 个 claim-relations，按文档/目标/发布日期去重生成 `196` 个事件，
  再按目标/日期聚合成 `176` 行日面板。规则冻结为：signed strength=`strength_score × direction`，
  多目标 claim 等权拆分；事件日取 `published_at`，同时保留 `available_at`，后续必须用可见时点
  与入场日比较，不能把历史发布日期直接当成可交易时点。产物为
  `tmp/policy_5y_backfill_20260827_r01/policy_event_factor_panel_20260830_r01`，events=
  `40d89d177764a117c1302376b4a96f55fc7b4afb9d4bf01345dfafd26eda2c07`，daily=
  `e62a191fab6e322367270586bfc5ca90515a6b900beab70a121ccb5c67afb08c`，summary=
  `32efef4b174b13f529af947a4e04591ba7b4df758a203616ef66394251c26fc8`，manifest=
  `968a022312311fcab05c9a37e090056a6caa0438097edb7a327a85a74ecf7266`。该面板是
  `candidate_only`，`factor_ready=false`、`return_data_loaded=false`、`ic_oos_run=false`，
  不注册因子、不改变旧 JSON、不解锁 Gate；本轮 `llm_calls=0`、`network_calls=0`。

- **confirmed (research-only, 2026-08-29):** L3 增量分类按有界范围
  `2026-08-16..2026-08-29` 完成 `14/14` 天、`549` 条；raw q1 与 L3 `infoCode`
  `549/549` 对账，缺失、重复、额外记录均为 `0`，错误为 `0`。审计规则 v2 使用
  `confidence=normal` 的每日方向门槛，并在 normal 样本不足时使用最近 3 个 q1 活跃日、
  最少 50 条的滚动窗口；全样本方向异常仅作 observation。最终报告
  `tmp/l3_quality_audit_20260829_r04.json` 状态为 `PASS`，文件 SHA-256 为
  `8b3d5eccba3186b15529b6057ec1c67f5862b305a204d864c7e922d69b995121`，内部报告哈希为
  `fb456821c64c378eaf61d9aee0c9075696826647d1eb2673b09f8a65b1b9a4da`；聚焦测试为
  `10 passed`，`py_compile` 和 `git diff --check` 通过。08-21 的全样本比例
  `0.166667` 保留为 observation，08-18/19 各有 1 条 `logic` 超长 observation；
  后续仍仅在 raw/L3 完整性或 schema/错误率/非法方向等硬错误，或 normal-confidence
  每日样本 `>=10` 且方向比例越界，或 normal 样本不足时最近 3 个 q1 活跃日累计
  `>=50` 且滚动方向比例越界时触发 `HOLD`；低置信度/全样本方向异常、logic 或 signals
  长度异常继续作为 observation。`research_only=true`、`gate_unlock=false`、
  `production_allowed=false` 保持不变。
- **confirmed (research-only reuse, 2026-08-30):** 行业线与官方政策线一样采用分层解耦：
  已完成的 L3 分类结果直接复用，`industry_report_l3_agg.py` 的日聚合、质量审计、行业行情更新
  和 IC 重算均不需要重新调用 LLM。当前冻结范围的原始 q1/L3 对账为 `68,846/68,846`，最近增量
  为 `549/549` 且错误为 `0`；只有新增原始研报、受影响 L3 缺失/错误，或模型/提示词/输出契约
  变化时，才对有界受影响范围增量重跑，不做全量 LLM 重跑。

- **confirmed (research-only, 2026-08-29):** 行业/政策因子新增统一的
  `factor-fund-scope-v1` 适用域路由：行业因子以行业代码对应的行业基金池为主
  分母，其他基金只能作为控制；政策 target 先经显式 target/subset 到行业代码，
  再路由到相关行业基金池。无法映射的 target 保持 `unknown`，不广播到全市场，
  不因无关板块基金的弱表现稀释相关因子。当前成员资格仍是静态名称/行业池研究
  代理，不是历史 as-of 持仓或生产权限；路由结果继续保持 research-only。

- **confirmed (research-only config, 2026-08-29):** 政策探针固定使用
  OpenAI-compatible `https://ai-pixel.online/v1`、`gpt-5.6-luna` 和
  `reasoning_effort=high`；密钥只允许通过当前进程环境传入，不写入仓库、memory
  或日志。若端点返回 blocked，保留原始结果并暂停重试，不改变 Gate。

- **confirmed (research-only, 2026-08-27):** The five-year policy backfill
  now has a deterministic unique research view of `500/500` completed
  candidates. If a later policy result is questioned, return to this
  extraction/evidence-binding layer first; do not jump directly to target
  normalization, return validation, factor registration, or Gate review.

- **confirmed (research-only, T strategy):** 已完成固定 seed `20260824` 的本地基金随机
  100 只样本 v5/v5.1 对照。样本边界为本地 `funds_universe.csv` 与 NAV 目录交集：
  catalog `135`、交集 `129`、达到 warm-up 的 `121`，抽样代码 SHA-256 为
  `8407726968fc931ca53c24b9353ec273c44cb7ae50d13bce77e9f9d3cc3c0a1c`。结果仅用于
  研究诊断，不构成正式回测、Alpha、source approval 或 Gate 解锁。
- **confirmed (research-only, T strategy):** base-cost 下 v5 平均收益 `0.15%`、平均
  最大回撤 `-0.88%`；v5.1 平均收益 `22.16%`、平均最大回撤 `-18.79%`；同批买入并持有
  平均收益 `90.02%`、平均最大回撤 `-35.36%`。v5.1 holdout 平均收益 `17.31%`，
  同口径买入并持有 holdout 平均约 `55.53%`，仍未击败长期持有。
- **confirmed:** 低回撤的主要来源是低资金暴露而非已证明的择时 Alpha：v5 平均资金暴露
  约 `0.39%`、62/100 只没有执行买入；v5.1 平均暴露约 `29.29%`、4/100 只没有买入。
  当前 anti-smile 机制应视为风险控制候选，不能视为收益来源；Gate 控制仍为
  `research_only=true`、`gate_unlock=false`、`production_allowed=false`。

- **confirmed:** 对现有 immutable overlay 的只读跨窗口/OOS 可行性核查完成：当前 1,959 只稳定
  cohort 的全交集仍只有 148 个真实 NAV 日期（2025-11-28..2026-08-20）；按 2024-02-23
  时已有至少 252 条历史观测冻结 1,639 只成熟 cohort，则共有 576 个共同真实日期
  （2023-02-03..2026-08-19），可形成约 `262/97/168` 个共同日期的 train/validation/holdout
  窗口。该结果只证明 OOS 可行性，不构成收益、Alpha、来源批准或 Gate 结论。
- **confirmed (research-only):** 经用户授权，已复用 immutable overlay 对冻结的 1,639 只成熟
  cohort 完成固定 `v4.2` 重放；产物为 `D:\tmp\research_nav_oos_20260824_mature1639_r01\v42_mature1639`，
  1,639/1,639 基金目录和每只 9 个结果文件完整，聚合共同真实日期为 576 个
  （2023-02-03..2026-08-19）。按 `262/97/168` 个观测日切片的基础成本策略收益为
  `15.89%/23.61%/12.35%`，同口径买入并持有为 `20.18%/31.00%/28.50%`，超额为
  `-4.29/-7.38/-16.15pp`；自定义报告 SHA-256 为
  `518ae1c398aaabe90fb78c60490bf974fa00a45537dbcdee9b18a4add6fbeda1`。
- **confirmed:** “一直买入并持有”按定义从成熟 cohort 的首个共同真实 NAV 日 `2023-02-03`
  开始，以 `100,000` 初始资产持有到最后共同日期 `2026-08-19`（`2026-08-20` 无全 cohort
  共同观测）；期末为 `153,229.31`，最终盈利 `53,229.31`（`+53.23%`），不是最终亏损。
  期间最大回撤为 `-54,675.09`（`-28.14%`），从 `2026-06-30` 的 `194,287.51` 回撤至
  `2026-07-30` 的 `139,612.42`。结果仍是本地 research-only unit-NAV 诊断，不构成正式
  回测、Alpha、来源批准或 Gate 解锁。

- **confirmed:** 行业 L3 全量已完成；看门狗记录待跑为 0 后退出。现有 L3 聚合日文件已到
  2026-08-14。
- **confirmed:** 已按待办完成本地研究验证：`scripts/research_industry_factor_mine2.py`
  产出 `results/research/industry_factor_mine2_ic.json`；`net_signal` 的 H=5/10/20
  IC 为 `0.0178/0.0225/0.0516`，正 IC 率为 `53%/54%/63%`。该结果仅为研究诊断，
  不构成因子晋级或收益/Alpha 结论。
- **confirmed:** 已完成 `rev_amt`/市场状态诊断与全量行业因子复核，产出
  `data/factor/industry_ic/industry_factor_fix.json` 和
  `data/factor/industry_ic/industry_factor_check.json`。`rev_amt` 在 2023--2026
  年度 H=20 IC 均为正（`+0.0554/+0.0765/+0.0704/+0.0401`），但仍保持研究-only。
- **confirmed:** 已重跑行业因子注册入口 `scripts/register_industry_factors.py`：合并 33 个
  H20 行业 IC 结果，生成 `data/factor/ic/ic_industry_all_2026-08-22.json`，并更新独立的
  `data/factor/registered_industry_factors.json`（6 个 catalog 行业因子）。这些因子仍为
  `candidate/untested/selection_eligible=false`，没有写入或混入基金级注册表。
- **blocked:** 基金级 `scripts/ic_all_sources.py` 已具备 NAV `source_id/source_version`
  元数据并完成研究级运行；当前 200 只中 198 只进入 IC，`162201` 和 `121002`
  分别因最大日期间隔 47 天和 62 天被质量规则 fail-closed 排除。不能用文件名、
  手工元数据或填充数据绕过该规则；整体 Gate 仍保持关闭。
- **confirmed:** 对上述两个固定代码做了 2026-08-22 的只读 AKShare 复核：当前
  `fund_open_fund_info_em(..., indicator="单位净值走势", period="成立来")` 仍以
  `2004-04-29 -> 2004-06-30` 和 `2003-04-25 -> 2003-06-11` 开始，未返回可用于
  补缺的真实中间观测。固定有界 harvest `D:\tmp\nav_gap_check_20260822_r01`
  对 2/2 目标返回 host-verified、hash-verified、`INTERFACE_EXPLICIT_OBSERVED`；
  manifest SHA-256 为 `b3e3b03daa3d51d02e04f99f87597004c655c719fd2f13860f36a7eb20bcfd84`，
  stable evidence SHA-256 为 `25f1bca3f7ce9f73f4e7f811f0701ab84081d92922b2d1dd9e525e451153c945`；
  两个原始 body SHA-256 分别为 `426e6f3f5f5b51403c46ce0ddae246b8abaced98c5efaa5a0e678e13a6ec3cd1`
  和 `d0dcc5bf741d94bf2f821caf0997eb177c01a49f17faa89eddb6c27ef7f05eac`。
  不得插值、前值填充或静默补零；两只基金继续排除。
- **confirmed:** NAV 严格研究标准已冻结：显式 `unit_nav`、有限正值、日期唯一且严格递增、
  至少 1,260 条观察/5 年历史、最大缺口不超过 45 天，并通过 CSV 与 sidecar 哈希校验；
  全量筛选为普通候选 2,316、技术阻断 125，严格研究队列仅 5/50 合格。
- **confirmed:** `D:\tmp\nav_expansion_20260822_r01` 与 `r02` 两个不可变 transport round
  均为 50/50 `HARVEST_COMPLETED_NO_ADMISSION`；两批目标不重叠，离线比较不构成语义或来源批准。
- **confirmed:** 已完成 r02 离线重解析：50/50 body 哈希、manifest/fetch/index/jsonl 哈希均匹配，
  共 236,002 条显式 `unit_nav`；代码绑定、有限正值、日期唯一递增均通过。仅 `121002`
  最大日期缺口为 62 天，超过冻结的 45 天阈值。
- **blocked:** r02 独立 source-truth audit（`D:\tmp\nav_truth_audit_20260823_r02_local`）返回
  `ready=0/50`、1 个 `BLOCKED`、49 个 `NOT_READY`，result hash 为
  `20c12dc07907ca90d0425607cc7949be97b73761828a647d6957636d9330c064`；哈希 50/50 通过，
  但 identity、as-of、coverage 完整性和 license 仍未证明。r01/r02 comparator 重放哈希为
  `0de115d171c541fae6321cc5e50287dec2f75485c587e78e7d4cd83090ab91eb`，结论仍为
  `NO_TRANSPORT_IMPROVEMENT`。
- **confirmed (research-only):** 行业/因子正式收益分布验证已按多窗口、去重叠、IS/OOS、
  独立控制和费用档完成；结果没有显示跨窗口、费用后稳定增量，不能把本轮结果提升为正式
  因子、回测可信度、Gate、shadow 或生产权限。
- **pending:** L3 质量观察和后续因子/策略研究仍需独立控制与时间切分。
- **pending:** 工作树存在本次整理之外的大量未提交/未跟踪改动；本次只处理本文件，
  未替换、回滚、暂存或提交其他内容。
- **blocked:** QDII 持仓穿透补数继续暂停，不进行新的网络/API 采集或报告生成。
- **confirmed:** 最新 research-only v1/v2/v3 重跑覆盖当前可运行 NAV 目标 `1,984/1,984`，
  40 批 verified fetch、0 失败；逐只结果全部保留，等权汇总只使用稳定 cohort `1,959/1,984`
  （98.7399%），共同真实 NAV 窗口为 `2025-11-28..2026-08-20` 的 148 个观测日。
- **confirmed:** base-cost 下 v1/v2/v3 策略收益分别为 `2.84%/6.04%/29.35%`，同窗口
  买入并持有基准均为 `27.70%`，超额分别为 `-24.86pp/-21.65pp/+1.66pp`；超额定义为
  `策略收益 - 同窗口买入并持有收益`。
- **blocked:** 该结果仍是临时 local `unit_nav` overlay 的研究诊断，不构成 source approval、
  正式 NAV admission、正式收益/回测结论或 Gate 解锁；`research_only=true`、
  `gate_unlock=false`、`production_allowed=false` 保持不变。
- **confirmed:** 已新增并完成 v4 研究性全量 replay：以低位回撤/超卖 + MACD 上穿确认建仓，
  以超买 + MACD 下穿确认收手；base-cost 期末收益约 `1.70%`，买入并持有为 `27.70%`，
  超额约 `-26.00pp`，但组合最大回撤约 `-1.91%`。v4 当前应视为回撤控制候选，不是收益增强结论。
- **confirmed (research-only, 2026-08-26):** 按原脚本和原输入重跑行业/因子正式收益
  分布验证；产物为 `D:\tmp\policy_industry_return_validation_20260826_r01\formal_return_validation.json`，
  SHA-256=`65739eec4461c63c960b71d6231f1611b1642bc95b738cdef5efa4eaed2643d7`，脚本哈希为
  `542e7a39798246d3d46e6d5de6c26dc1d3c8066671f52f601f3fb877bd39a863`，与 8 月 24 日轮结果
  一致；运行声明 `no_network=true`、`research_only=true`，输入为 90 个行业、876 个观测日。
  `fold_1` 选 `rev60_llm_bull k3 M`，OOS 基础费率年化 `48.2925%`、相对等权超额
  `-6.2403pp`、压力费率超额 `-9.1254pp`；`fold_2` 选 `rev60_llm_net k5 M`，OOS 基础费率
  年化 `12.0442%`、相对等权超额 `-0.3086pp`、压力费率超额 `-2.8325pp`。结论仍为跨窗口、
  费用后增量不稳定；政策候选状态为 `not_eligible_for_formal_return_validation`，不晋级、不解锁 Gate。
- **confirmed (research-only, 2026-08-26):** 已完成现有本地持仓快照的第一层粗行业拆分，
  60 只基金、235 条记录；产物为 `D:\tmp\fund_industry_split_20260826_r01\fund_industry_split.json`
  和 `.csv`，JSON SHA-256=`1a76d583270d3aeca63db5751ddc9a11b01041c64427e8ac6d3cc5cbd758023f`。
  最新日期并非共同 as-of（2025-12-31..2026-06-30）；现有 THS 细行业映射仅覆盖报告权重
  `33.56%`，`制造业`等 9 类仍未细分或未映射。该基线只用于暴露覆盖审计，不用于基金级 IC 或收益结论。

## 2026-08-30 Historical As-of Fund Pool Pilot (research-only)

- **confirmed (implementation):** Added the independent historical membership
  lane in `core/historical_fund_pool.py` and the public wrapper
  `resolve_historical_industry_scope(industry_codes, as_of, *, membership_store)`.
  The current snapshot route and its static pool are not replaced.
- **as-of contract:** A disclosure is selectable only when
  `report_date <= publication_datetime <= available_datetime <= as_of`.
  Missing dates, contradictory order, future visibility, non-official/AKShare
  source records, and invalid timestamps fail closed to `unknown_scope`.
  Date-only as-of inputs are treated as the end of that research day; an
  explicit timestamp retains timestamp precision.
- **evidence and mapping contract:** Official manager records have priority
  over regulator records. Raw payload, official URL, original hash, crawl time,
  report period, publication time, available time, and mapping version are
  retained. Stock-to-industry mappings require an effective interval
  `mapping_effective_from <= report_date < mapping_effective_to` and an
  explicitly verified official source; the current static THS dictionary is
  never promoted automatically.
- **membership semantics:** Top-N holdings can establish positive exposure but
  cannot establish absence. `not_applicable` requires complete industry
  allocation or complete holdings with effective historical mappings. Fund
  lifecycle intervals are applied before routing, and A/C share classes remain
  separate identities.
- **pilot selection:** `scripts/research_fund_pool_asof.py` and
  `select_pilot_funds()` deterministically select 100 rows from current r02:
  `80` with positive industry exposure, `10` current `unknown`, and `10`
  classified rows without confirmed positive exposure. The read-only r02
  check produced `100/100` and covered `35` observed industry codes.
- **independent artifacts:** The command writes
  `disclosure_evidence_rounds.jsonl`, `fund_pool_membership_asof.csv`,
  `industry_pool_coverage_asof.csv`, and `fund_pool_asof_manifest.json` under
  a separate research directory. The manifest records the fixed scope
  `2023-01-01..2026-08-30`, report periods `2022Q4..2026Q2`, source/input
  hashes, coverage checks, and `historical_membership_proven=false`.
- **verification:** Fixed local fixtures cover new/liquidated funds, delayed
  disclosure, duplicate reports, missing/contradictory dates, Top-N evidence,
  missing/static industry mappings, source priority, A/C separation, and
  coverage partitioning. Targeted tests passed `40`; Ruff checks and Python
  compilation passed.
- **boundary:** No official historical disclosure harvest was performed in
  this execution. The pilot is a source/contract validation lane only; all
  outputs remain `research_only=true`, `gate_unlock=false`, and
  `production_allowed=false`. Do not use it to claim Alpha, formal backtest
  validity, complete historical universe coverage, or to unlock any Gate.

## 2026-08-27 Policy Five-year v8 Backfill Completion (research-only)

- **Frozen scope:** `500` candidates were frozen for the five-year policy
  window, excluding the existing v8 set of `132` candidates. The frozen
  manifest is `tmp/policy_5y_backfill_20260827_r01/batch_500/policy_candidates.v8.batch500.jsonl`.
- **Coverage:** the four initial workers persisted `504` raw records for
  `466` unique candidates (`459` completed and `7` failed-only); `34` were
  not attempted. Two disjoint recovery workers processed those `41` IDs
  (`21/21` and `20/20` completed, no failures). Across all append-only
  inputs there are `545` records, `500` unique candidates, and a completed
  result for every candidate.
- **Deduplication:** `45` candidate IDs occur more than once, and all `45`
  duplicate groups contain conflicting full records because overlapping
  workers made independent model calls. Raw files were not changed. The
  deterministic selection and audit are implemented by
  `scripts/merge_policy_probe_batch.py`; the `45` groups are listed in
  `official_policy_gpt56_luna.v8.batch500.unique.conflicts.jsonl`.
- **Unique research view:**
  `official_policy_gpt56_luna.v8.batch500.unique.jsonl` contains exactly
  `500` completed records and `5,000` claims: `4,982` observed and `18`
  ambiguous. After selecting the best valid duplicate where available,
  `489/500` records have `validation_ok=true`, `11` do not, and the selected
  view still contains `13` evidence mismatches. These are review findings,
  not silently repaired claims. The selection order is completed status,
  `validation_ok=true`, zero evidence mismatch, JSON success, no validation
  errors, then declared input-file order.
- **Reproducibility:** the selected-manifest SHA-256 is
  `f4fd16b4caabf6bb87b3ba90cabe80c8b7e5409c0c0155c8401fe384063426a7`;
  the unique-view SHA-256 is
  `aaeee1df87db53feba4dd726a76f5961ba33662da3066427cef5924e8df3070a`;
  the conflict-audit SHA-256 is
  `ce7ed2201562dc44f5d743682c6e54701023b2d07df4a2b7a60e61529e802a02`.
- **Boundary:** all records remain `research_only=true`,
  `official_evidence=false`, and `production_allowed=false`; the gate is
  `pause_expansion`. No policy factor, signal, formal return validation, or
  production artifact was created. The v8 output is an extraction-quality
  corpus only and does not establish policy semantic correctness or a fund
  return relationship.
- **Priority handoff:** before using these records for target mapping or
  factor/return research, resolve the `11` invalid records, `13` evidence
  mismatches, and the stochastic duplicate conflicts at this extraction
  layer. This is the first return point if a downstream policy result looks
  wrong; do not bypass it by promoting a selected record.

## 2026-08-26 Formal Return Validation Rerun

- **confirmed (research-only):** 使用 `rtk python scripts/research_policy_industry_return_validation.py`
  并指定新输出目录完成重跑；未发起网络/API 请求，未写入 `data/**` 或 `results/**`。
  该轮产物与 2026-08-24 轮 SHA-256 相同，证明当前输入下结果可复现。
- **confirmed:** 数据与执行契约为 90 个行业、876 个观测日（2023-01-03..2026-08-14），
  信号日 `r` 收盘、`r+1` 成交缓冲、首笔收益 `r+2`，基准为当日可用行业等权；费用档为
  `0/0.2%/0.4%/0.6%`（月调仓）和 `0/0.3%/0.65%/1.0%`（双周调仓）。
- **confirmed:** 两个去重叠 OOS 窗口均按 IS 基础费率选参：`fold_1` IS=`2023-04-04..2024-06-30`、
  OOS=`2024-07-01..2025-06-30`，选中 `rev60_llm_bull k3 M`，基础费率年化 `48.2925%`，
  等权基准年化 `54.5328%`，超额 `-6.2403pp`，压力费率超额 `-9.1254pp`；`fold_2` IS 扩展至
  `2025-06-30`、OOS=`2025-07-01..2026-08-14`，选中 `rev60_llm_net k5 M`，基础费率年化
  `12.0442%`，等权基准年化 `12.3528%`，超额 `-0.3086pp`，压力费率超额 `-2.8325pp`。
- **decision:** 正式验证流程已完成，但行业因子没有显示跨窗口、费用后稳定增量；政策候选仍无
  稳定 `target_id`/人工强度评审，保持 `research_only=true`、`selection_eligible=false`、
  `gate_unlock=false`、`production_allowed=false`。后续只做 L3 质量观察和事前冻结的研究，
  不在现有窗口继续调参或扩样。

## 2026-08-26 Fund Industry Split Baseline

- **confirmed (research-only):** 使用本地 `data/research/fund_industry_allocation.json` 完成粗行业
  拆分，保留未映射类别，不用名称强行归类；60 只基金、235 条行业配置记录，来源快照日期分散于
  `2025-12-31..2026-06-30`。
- **confirmed:** 现有关键词/大类到 THS 的诊断映射覆盖 59 只基金的至少一条记录，但仅覆盖报告
  权重 `33.56%`；`制造业`占主要未映射部分，因此当前不能视为 90 行业级基金暴露。
- **decision:** 该产物只作为拆分基线和缺口清单；下一步先补历史 `as-of` 持仓可见性与完整股票→
  行业映射，再进行基金级 IC。保持 `research_only=true`、`gate_unlock=false`、
  `production_allowed=false`。

## 2026-08-26 Local Fund Holdings Gap Audit

- **confirmed (research-only, no network):** 对行业拆分目标 60 只基金与本地持仓文件做了只读审计；
  `data/reports/fund_holdings.csv` 共 435 行、87 只基金、160 只股票，只有
  `fund_code, stock_code, stock_name, weight_pct` 四列。
- **confirmed:** 本地持仓文件缺少 `report_date`、`publication_date`、`available_date`；按严格规则
  `report_date <= publication_date <= available_date <= as_of`，不能证明任何历史可见性。文件修改时间
  仅作审计信息，不作为持仓日期。
- **confirmed:** 行业拆分目标来自 `data/research/fund_industry_allocation.json`；目标 60 只与本地
  `fund_holdings.csv` 的基金代码交集为 `0`，目标覆盖率为 `0%`。该行业配置文件的
  `latest_date` 是配置快照日期，不是股票持仓披露/可用日期。
- **blocked:** 本地没有可用于目标基金的历史持仓；不能把 87 只非目标基金拼接到 60 只目标基金，
  也不能用当前快照进入基金级 IC 或收益验证。`local_history_ready=false`、`as_of_ready=false`。
- **artifact:** 缺口报告位于 `D:\tmp\fund_holdings_gap_20260826_r01`，包括
  `gap_report.json`、`target_holdings_gap.csv`、`gap_report.md` 和 `manifest.json`；manifest
  SHA-256=`35748e57c14bb0e0451b64ffa27c5896bb7008fbd0bd82d4f7e404f244afd089`。
- **decision:** 下一步需明确批准一个有边界的国内基金持仓来源和时间范围，并取得带三类日期字段的
  原始记录；完成来源、字段语义、时序和覆盖审计后再进入基金级验证。保持
  `research_only=true`、`gate_unlock=false`、`production_allowed=false`。
- **handoff:** 本轮“补持仓”仅完成本地盘点与缺口报告，未新增持仓数据文件；后续等待明确的来源、
  基金范围、历史区间及采集授权。

## 2026-08-24 Policy / Industry Factor Return Validation

- **confirmed (research-only):** 新增并运行 `scripts/research_policy_industry_return_validation.py`，
  只使用本地行业指数、L3 行业因子和本地政策候选；执行口径为信号日 `r` 收盘、`r+1`
  成交缓冲、首笔收益 `r+2`，行业基准为当日可用 90 行业等权，费用档为
  `0/0.2%/0.4%/0.6%`（月调仓）和 `0/0.3%/0.65%/1.0%`（双周调仓）。产物为
  `D:\tmp\policy_industry_return_validation_20260824_r01\formal_return_validation.json`，
  SHA-256=`65739eec4461c63c960b71d6231f1611b1642bc95b738cdef5efa4eaed2643d7`；脚本哈希为
  `542e7a39798246d3d46e6d5de6c26dc1d3c8066671f52f601f3fb877bd39a863`。
- **confirmed:** 行业指数数据为 90 行业、876 个观测日（2023-01-03..2026-08-14）；
  两个非重叠 OOS 窗口均按基础费率在 IS 上选参：
  `fold_1` IS=`2023-04-04..2024-06-30`、OOS=`2024-07-01..2025-06-30`，选中
  `rev60_llm_bull k3 M`，OOS 年化 `48.29%` 对等权 `54.53%`，超额 `-6.24pp`，压力费率
  超额 `-9.13pp`；`fold_2` IS 扩展至 `2025-06-30`、OOS=`2025-07-01..2026-08-14`，
  选中 `rev60_llm_net k5 M`，OOS 年化 `12.04%` 对等权 `12.35%`，超额 `-0.31pp`，压力费率
  超额 `-2.83pp`。零成本分别为 `-0.31pp/+4.90pp`，增量不能跨窗口稳定保留。
- **confirmed:** 独立控制显示组合收益主要由市场反转和市场暴露解释：同 `k/freq` 的纯
  `rev60` 基础费率超额为 `-2.52pp/-6.65pp`，`rev_amt` 为 `-6.11pp/-0.55pp`；固定
  `k5_M` 的 `net_signal` 基础费率超额从 `+11.39pp` 变为 `-10.50pp`，`f1_nweight`
  从 `+10.01pp` 变为 `+26.05pp`，存在明显窗口不稳定。`rev_amt` 虽有全样本 IC 诊断，
  当前没有通过独立收益验证。
- **confirmed:** 同步重跑的历史研究结果另存于
  `D:\tmp\policy_industry_return_validation_20260824_r01\industry_factor_isoos.json`
  （SHA-256=`5b67d0dfe3091128434408eeb37e5c2daa49c4559e98a96e1c01ac4a2fdab030`）、
  `industry_rotation_isoos.json`（`e08ac1f3b3fceaab6faa8dc70f263115c34df9cc3bd6a86fa6ef73923bc28718`）和
  `industry_f1_fee_wf.json`（`29bc0087ef9638d5dd6032642cbd3273fc42f8fc3b7d246d82f4d5b59884d9cc`）。
  这些文件保留为口径对照，不把单次基金池高超额直接当成行业因子 Alpha。
- **confirmed (policy eligibility):** 官方 v7 探针仅 `20` 篇、`199` 条主张（`198` observed），
  时间 `2024-01-02..2025-07-30`，单一部委；`target_id` 非空为 `0`，目标归一化虽有
  `154/198` 条命中子集，但 `target_status` 仍全部为 `temporary`；`strength_score` 尚未人工
  评审。故三张政策卡仍为 `not_eligible_for_formal_return_validation`，不注册、不写
  `policy_store`、不进入 Gate。
- **confirmed (exploratory proxy only):** 官方候选元数据的农业农村部发文计数代理有
  `444` 条（194 个映射交易日；按 20 个交易日去重为 27 个事件），农业指数相对全行业等权
  的 20 日事件超额均值为 `-0.8853%`，去重事件为 `-0.1037%`，不能证明政策收益。
  legacy `data/factor/daily` 有 `1828` 个快照（2021-07-01..2026-07-06），真实项来源混合
  `央视新闻=688`、`研报聚合=651`、`财联社=2`，仅作 exploratory；严格运行
  `policy_pool_backtest` 时 135 只基金 NAV 全部因 source contract 被拒，未产生收益结果。
- **decision:** 当前主线结论是“行业因子尚未证明跨窗口、费用后稳定增量；政策因子尚不具备
  正式收益验证条件”。保持 `research_only=true`、`selection_eligible=false`、
  `gate_unlock=false`、`production_allowed=false`；下一步优先完成政策人工评审、稳定 target→
  行业映射和跨部委/跨年语料，再重跑收益验证，不继续在现有行业组合上调参扩样。

## 2026-08-24 Random 100-fund V5/V5.1 T Strategy Research

- **confirmed:** 使用本地 catalog/NAV 交集做固定 `seed=20260824`、`sample_size=100` 的
  研究-only 抽样；catalog 为 `135`、交集为 `129`、eligible 为 `121`，其中 eligible
  lane 为显式 `unit_nav=2`、sidecar 明确声明 unit-NAV 研究口径的 legacy `nav=119`。
  研究输入为 `unit_nav_unadjusted_research_only`，未写入 `data/**` 或 `results/**`。
- **confirmed:** v5 当前基线产物为
  `D:\tmp\random_fund_v5_20260824_local_r04\research_report.with_hash.json`，报告
  SHA-256 为 `d5f71c0f92eea825bb9d84f1f39e57d52dcd3face9a0e699762bef6b04736dc2`；v5.1
  产物为 `D:\tmp\random_fund_v51_20260824_local_r01\research_report.with_hash.json`，
  报告 SHA-256 为 `affbc903e1b5fb1a4119f874e8585c33b440bd76b777fb9c857b5f46aa29356e`。
  两轮 selected code hash 一致，报告、sample selection、fund summary 文件哈希校验通过。
- **confirmed:** base-cost（买入 20bp、卖出 50bp）横截面结果：v5 平均收益 `0.1483%`、
  中位数 `0%`、正收益比例 `14%`、平均交易 `1.08`；v5.1 平均收益 `22.1632%`、中位数
  `12.4486%`、正收益比例 `61%`、平均交易 `18.38`。v5.1 相对 v5 有 `61` 只收益更高、
  `35` 只更低、`4` 只相同；但跑赢买入并持有的比例为 `11%`，低于 v5 的 `14%`。
- **confirmed:** v5.1 的 zero/base/stress 成本平均收益分别为 `28.007%/22.163%/16.695%`；
  平均最大回撤分别为 `-17.270%/-18.792%/-20.693%`。回撤低于同批买入并持有的基金比例
  为 `98%`，但仍未获得长期持有的收益水平。
- **confirmed (rule diagnosis):** v5 的有效入场是 ready + `drawdown_60 <= -5%` +
  超卖 + MACD 上穿，并叠加 v1/v2 联合看空否决、单仓、不加仓、25% 现金预算、保护性
  `-20%` 退出和 5 个观测日冷却；v3 与 v4 的超跌条件高度嵌套，v4 entry 已隐含 v3 dip，
  不是四个独立策略的多元 ensemble。v5.1 只增加 v1/v2 同时 buy 的强趋势入场并提高到
  75%（反弹入场 50%），退出规则保持 v5 不变。
- **confirmed (rule diagnosis):** v5 平均资金暴露仅 `0.385%`、有仓位观测日 `1.50%`，
  `62/100` 只没有执行买入；v5.1 平均暴露 `29.289%`、有仓位观测日 `38.793%`，
  `4/100` 只没有执行买入。当前低回撤主要由现金拖累和低暴露机械产生，而非已证明的
  入场/退出择时优势；严格 next-real-NAV 执行、252 条 warm-up、交易成本和 tactical
  清仓进一步使策略落后 100% 暴露的买入并持有。
- **pending:** 后续若继续研究，应使用风险匹配的长期持有基准，并测试核心仓位 + T overlay、
  部分降仓/滞回退出和趋势状态仓位，而不是继续叠加超跌入场过滤。未获用户另行要求前，
  不将 v5/v5.1 提升为生产策略，不解 Gate、不进入 shadow 或实盘。

## 2026-08-24 V5.2 Core/Overlay Exposure Research

- **confirmed (research-only):** 使用同一固定 seed `20260824`、100 只基金和同一
  `unit_nav_unadjusted_research_only` 输入，对照固定暴露 `25%/50%/75%/100%`、v5、v5.1
  以及 `50% 核心长期持有 + 50% v5.1 T sleeve`。产物为
  `D:\tmp\random_fund_v52_overlay_20260824_local_r02`，100/100 基金均完成 7 个策略、
  3 个成本场景，共 `2,100` 条基金策略记录；报告 with-hash SHA-256 为
  `ff976dae37e77c660f9da0a24874ad0346434b911226542b4d07e2e0340431d7`，selected code
  SHA-256 仍为 `8407726968fc931ca53c24b9353ec273c44cb7ae50d13bce77e9f9d3cc3c0a1c`。
- **confirmed (base-cost, buy 20bp/sell 50bp):** `core50_v51_overlay50` 平均收益
  `55.90%`、中位数 `33.02%`、正收益比例 `81%`、平均最大回撤 `-25.63%`，validation/holdout
  平均收益为 `30.05%/36.85%`。同样 50% 固定暴露为 `44.82%/-21.34%`（收益/回撤），
  因而 overlay 相对风险匹配基准增加约 `11.08pp` 全周期收益、`7.77pp` holdout 收益；
  这说明 T sleeve 在本样本中有增量，但也增加回撤。
- **confirmed (exposure attribution):** 50/50 overlay 仍低于 75% 固定持有的
  `67.23%/-28.86%` 和 100% 固定持有的 `89.64%/-35.36%`（平均收益/平均最大回撤）。
  zero/base/stress 成本下 overlay 平均收益为 `59.01%/55.90%/52.98%`，holdout 为
  `38.64%/36.85%/35.16%`；成本上升后结论仍在，但尚未证明可迁移的 Alpha，收益优势不能
  归因于信号单独产生。
- **confirmed (mechanism explanation):** 低回撤和低于长期持有的收益来自同一组机制：v5
  通过长期留在现金、严格 next-real-NAV 执行和清仓规则减少了市场参与；v5.1 提高有效暴露
  后收益上升，但 tactical 清仓、重新入场等待和交易成本又会错过部分上涨及反弹。固定暴露
  基准的平均收益近似随仓位从 `22.41%/44.82%/67.23%/89.64%`（25%/50%/75%/100%）
  递增，说明总收益的主因是暴露，而不是回撤控制本身创造收益。
- **confirmed (signal increment boundary):** 将 50% 核心长持替换为 50% v5.1 sleeve 后，
  相对同样 50% 固定长持增加 `11.08pp` 全周期和 `7.77pp` holdout（基础成本），可视为
  本样本中的信号增量；但该增量不足以弥补相对 75%/100% 长持少承担的市场暴露，也不能
  证明跨窗口稳定。换言之，v5.2 同时包含“核心仓位的参与收益”和“T sleeve 的有限增量”，
  不是单纯靠防回撤机制放大收益。
- **confirmed (scale-up):** 将样本扩大到全部 `121` 只 eligible 基金后，基础成本下
  `core50_v51_overlay50` 平均收益 `55.88%`、holdout `39.65%`，同口径 50% 固定长持为
  `44.11%/30.47%`，增量为 `11.78pp/9.18pp`；zero/stress 成本增量仍分别为
  `14.56pp/10.93pp` 和 `9.17pp/7.53pp`（全周期/holdout）。相比 100 只结果，平均增量
  没有消失，说明它不是单纯由抽样规模造成的偶然均值。
- **confirmed (stability boundary):** 全 121 只的逐基金配对比较中，基础成本下 overlay
  跑赢 50% 固定长持的比例为 `60.3%`（全周期）和 `56.2%`（holdout）；压力成本下降为
  `52.9%/47.1%`，且基础成本 holdout 的配对差中位数只有 `+0.64pp`，压力成本中位数为
  `0.00pp`。因此当前更准确的结论是“横截面平均增量在放大样本和成本压力下仍存在，但
  个体覆盖率和中位数优势偏弱”，尚不能称为稳定、可迁移的 Alpha。
- **confirmed:** 扩大样本后的 overlay 仍低于基础成本下 75%/100% 固定长持的
  `66.16%/88.21%`，说明增加样本没有改变“信号有有限增量，但总收益仍受核心暴露上限
  约束”的归因结论。全量产物为
  `D:\tmp\random_fund_v52_overlay_20260824_local_all121_r01`，报告 with-hash SHA-256 为
  `854cbb95a151262bd8366ceec94f0a6bcc5d1b6675731381b1d51d0154a2bb01`，共 `2,541` 条
  基金策略记录。
- **confirmed (1000-fund scale-up):** 将研究扩展到此前冻结 overlay 的 `1,984` 只显式
  `unit_nav` 文件，其中 `1,973` 只通过 252 条 warm-up，固定 seed `20260824` 抽取
  `1,000` 只，完成 `21,000` 条（7 策略 × 3 成本 × 1,000 基金）记录。基础成本下
  `core50_v51_overlay50` 平均收益/holdout 为 `93.18%/38.08%`，50% 固定长持为
  `68.12%/29.78%`，组合增量为 `+25.07pp/+8.30pp`；zero/stress 成本的
  全周期/holdout 增量仍为 `+30.99pp/+10.56pp` 和 `+19.73pp/+6.21pp`。
- **confirmed (1000-fund paired stability):** 基础成本下 overlay 相对 50% 固定长持在
  全周期/holdout 跑赢比例为 `83.9%/70.9%`；压力成本为 `78.4%/64.1%`。基础成本
  holdout 配对差的均值 `+8.30pp`（95% 正态近似区间 `+7.46pp..+9.14pp`）、中位数
  `+5.99pp`，但第 25 百分位为 `-1.09pp`；压力成本均值 `+6.21pp`（区间
  `+5.39pp..+7.04pp`）、中位数 `+3.89pp`，第 25 百分位为 `-2.81pp`。所以横截面
  平均增量在 1000 只规模上仍稳定为正，但并非每只基金、每个成本情景都稳定获益。
- **confirmed (strict attribution correction):** 上述 `+25.07pp` 不是纯 Alpha：50% 固定
  长持基准实际是“50% 市场暴露 + 50% 现金”，overlay 是“50% 核心长持 + 50% v5.1
  sleeve”，因此增量首先表示把现金替换成有波动的 T sleeve 后获得了正收益。overlay
  相对基础成本下 75% 固定长持的全周期/holdout 已落后 `-8.99pp/-3.55pp`，且平均最大
  回撤为 `-36.46%`，高于 50% 固定长持的 `-32.54%`；v5.1 本身平均收益 `50.13%`，
  仍远低于 100% 固定长持的 `136.23%`。因此当前证据支持“现金替代后的组合增量”，
  不支持“同等有效风险暴露下的可迁移择时 Alpha”。
- **confirmed:** 1000 只产物为
  `D:\tmp\random_fund_v52_overlay_20260824_overlay1984_sample1000_r01`，报告
  with-hash SHA-256 为 `c7831ed444a056614d012fdfeb5d02342933060bce399e1ecc13df6309bf6515`；
  样本 selected code SHA-256 为 `7a093a93f192b5df31368b7773d8790e27a11c174a9ab663416551a002953286`，
  输入 overlay manifest SHA-256 为 `0bb4b5aec23e75e1f0151401dfc529d7f5198c0cd5ad4cad962646b5aa4fa552`。
  该 overlay 仍是 `research_only=true`、未获 adjusted-NAV 语义批准，未写入正式 NAV 或
  `data/**`/`results/**`。
- **final conclusion:** 1000 只规模确认了“把现金替换为 T sleeve 后的平均组合增量”在
  holdout 和压力成本下仍为正；尚未确认风险匹配后的择时 Alpha。后续验证必须优先匹配
  实际有效暴露、拆分更多时间窗口并保留独立 OOS，不能仅依据 `+25.07pp` 全周期增量
  继续提高仓位或进入生产。
- **confirmed (implementation audit):** 初始 100 只版本的 `random_fund_v52_overlay_20260824_local_r01`
  因核心 sleeve 与 overlay 重复计入起始
  现金而使组合起始资产膨胀至 150%，已作废；`r02` 改为两个各自有资金的 50% sleeve，
  并由回归测试锁定组合首日总资产不被放大。不得引用该初始 100 只 `r01` 数值。
- **decision:** v5.2 当前只能作为“核心暴露 + T overlay”的研究候选；下一步应在多窗口、
  时间切分/OOS 和成本压力下验证核心暴露网格及趋势状态仓位，继续使用固定暴露风险匹配基准，
  不再仅叠加超跌过滤。不提升为生产、shadow 或实盘，不解 Gate；报告标记仍为
  `research_only=true`、`gate_unlock=false`、`production_allowed=false`。

## 2026-08-24 V5.2 Effective Exposure / Multi-window OOS

- **confirmed (research-only):** 已按上述 decision 完成最终代码版本的 1,000 只冻结样本
  独立窗口重放。每个窗口重新设置 `100,000` 初始资金，不继承上一窗口仓位；每个窗口仅使用
  窗口开始前的 `252` 条真实 NAV 观测作 warm-up，不插值、不前值填充，交易仍按
  `signal_date_then_first_real_nav_strictly_later` 执行。样本、NAV lane 和成本情景与此前
  1000 只研究一致。
- **confirmed (coverage):** 2021--2022、2023--2024、2025--2026（截至 `2026-08-20`）的
  独立 OOS 有效基金数分别为 `481/697/929`；历史不足 252 条的基金按窗口剔除，未补齐或混入
  其他 cohort。三窗口共 `2,107` 个基金-窗口样本，输出 `50,568` 条基金-策略-成本记录。
- **confirmed (effective exposure):** base-cost 下 `core50_v51_overlay50` 的横截面平均
  gross exposure 分别为 `61.86%/60.94%/75.08%`（三个窗口）。匹配基准不是简单把该值
  当作初始仓位，而是在每只基金、每个窗口和成本情景上二分求解固定长期持有的初始暴露，令其
  实际平均 gross exposure 与 v5.2 对齐；最终逐行最大绝对误差为 `5.6e-16`。
- **confirmed (risk-matched OOS):** v5.2 相对逐基金实际暴露匹配固定长持的配对差如下，单位
  为收益百分点：

  | window | n | base mean / median / win-rate | stress mean / median / win-rate |
  |---|---:|---:|---:|
  | 2021--2022 | 481 | `+4.52 / +2.78 / 71.3%` | `+3.55 / +1.93 / 63.6%` |
  | 2023--2024 | 697 | `-2.75 / -3.00 / 24.5%` | `-3.81 / -3.98 / 17.8%` |
  | 2025--2026 | 929 | `-1.92 / -2.39 / 38.6%` | `-3.19 / -3.68 / 33.6%` |

- **final conclusion:** 风险匹配后的增量没有跨窗口稳定性；2021--2022 的正增量在后两个
  OOS 窗口反转为负，压力成本下更差。因此 v5.2 的收益改善是行情状态依赖的 T sleeve
  表现，不足以证明可迁移择时 Alpha；不能据此继续提高仓位、解 Gate、shadow 或进入生产。
  固定 60%/65%/70%/75% 网格只用于暴露归因，不改变上述判断。
- **decision:** 暂停继续扩大样本和在同一窗口调参；v5.2 保留为 research candidate。若继续，
  只允许事前冻结的趋势状态仓位/降仓规则，在新的时间切分上做独立 OOS，并把“风险匹配后
  多窗口中位数和压力成本仍为正”作为必要门槛。
- **artifacts:** 最终产物为
  `D:\tmp\random_fund_v52_exposure_oos_20260824_sample1000_r03`；`research_report.with_hash.json`
  SHA-256 为 `6c53f0478f5f2536be0b418bb529c31c1038c4b360fd2d2ca510be4af32fcf16`，
  `fund_window_summary.csv` SHA-256 为
  `fb11a771f142de6696f388a67df2acd9dd02969c275c894a1e2bf14b68a47c22`，
  `paired_summary.csv` SHA-256 为
  `e68faf38c91dccbb280161ec866a23d8e29524a2d1aba42e6fce3f41359359d5`；最终分析脚本
  `scripts/random_fund_v52_exposure_oos.py` SHA-256 为
  `ad28a95c7e68d915d5eb701750e4941673eec07d56664af75336b06ced08f3b0`。
  产物保持 `research_only=true`、`gate_unlock=false`、`production_allowed=false`，未写入
  `data/**` 或 `results/**`。

## 2026-08-24 Signal-Hold / NAV-Factor Matrix

- **confirmed (research-only):** 按“买入信号 → 持有 → 技术信号终止卖出”的状态机，完成
  固定 `seed=20260824`、`1,000` 只显式 `unit_nav` 基金、三窗口、三档成本的完整矩阵。
  产物为 `tmp/signal_hold_factor_matrix_20260824_r04_fast`，输入 selected-code SHA-256 为
  `7a093a93f192b5df31368b7773d8790e27a11c174a9ab663416551a002953286`，输入清单内容 SHA-256
  为 `407c0b38d45775237c62d3938ce1d3c35db35a51ea38e5c31069d615167427a4`，清单文件 SHA-256
  为 `99048f36444c3640e1728c7ecaf11d2fdfb108493d017d23a58b2c27123c8688`。
- **confirmed (coverage):** 独立 OOS 窗口 `2021--2022/2023--2024/2025--2026`
  分别有 `481/697/929` 个有效基金-窗口样本，合计 `2,107` 个；不足窗口前 `252` 条真实
  NAV 观测的基金只记录为 skipped。输出 `132,741` 条基金-窗口-策略-成本记录，覆盖
  `12` 个主策略、`9` 个 matched-exposure 对照策略和 `3` 个成本情景。
- **confirmed (factor contract):** 每个窗口独立训练，严格只用窗口前数据；训练步长为
  `252` 天、每窗实际只有 `5` 个训练日期，未来收益 horizon 为 `20` 个观测日，选 ICIR
  前 `4` 个 NAV 因子。三窗模型均为 `fit`，事件分数覆盖均为 `100%`；选因子随窗口变化：
  `2021--2022=omega_ratio/rolling_calmar_2y/mom_1m/calmar`，
  `2023--2024=recovery_speed/rolling_calmar_2y/tail_ratio/avg_monthly_ret`，
  `2025--2026=hurst/ann_ret/avg_monthly_ret/hit_rate`。因子模型 ID 分别为
  `factor_t_v1_f429a90ad13c8d20`、`factor_t_v1_eda7c13058aa6492`、
  `factor_t_v1_a41ceb227e6dff65`。
- **confirmed (base-cost, mean return):** 买入并持有三窗平均收益为
  `-15.50%/-8.21%/+83.51%`，v5.1 为 `+5.48%/-7.27%/+27.37%`，
  `v5.1_factor_entry_all_in` 为 `+8.51%/-1.05%/+13.31%`，
  `v5.1_factor_entry_exit_all_in` 为 `-4.91%/-2.43%/+29.09%`；低回撤来自较低暴露，
  不能据此解释为击败长期持有。
- **confirmed (risk-matched OOS, mean delta in percentage points):** 相对每只基金、每个
  窗口实际 gross exposure 匹配的固定长持，`v5.1` 在三窗 base/stress 分别为
  `+9.33/-5.60/-3.69` 与 `+7.33/-7.77/-6.03`；`v5.1_factor_entry_all_in` 为
  `+12.98/-0.94/+2.06` 与 `+10.59/-1.11/+1.15`；
  `core50_v51_factor_overlay_all_in` 为 `+6.31/-0.46/+0.93` 与
  `+5.15/-0.54/+0.42`；`v5.1_factor_entry_exit_all_in` 为
  `+1.70/-2.07/+6.57` 与 `+0.55/-2.13/+6.11`。
- **confirmed (stability boundary):** 因子入场 all-in 的风险匹配窗口中位数为
  `+8.91/0/+0` pp（base），压力成本为 `+6.74/0/+0` pp；核心因子 overlay 中位数为
  `+4.10/0/0` pp。均值的正值主要来自 2021 窗口或少数成交，不能称为跨窗口、跨状态的
  稳定 Alpha；因子退出确认也只在 2025--2026 显示正均值，2023--2024 仍为负。
  匹配对照逐行 gross-exposure 最大绝对误差为约 `8.65e-13`，不是暴露匹配误差造成的结论。
- **verification note:** `12` 个主策略的逐基金收益均满足 zero/base/stress 成本单调不增；
  matched-exposure 对照按各成本情景重新求解初始暴露，个别行不具备该单调性，这是匹配
  目标随成本变化的结果，不能把 matched 行直接当作纯费用敏感性测试。
- **decision:** 买入信号持有框架能比低暴露 v5 增加参与度，但因子入场/退出确认没有证明
  费用后、风险匹配、跨时间窗口稳定增量；继续保持 research candidate，不据此提高仓位、
  不注册正式因子、不解 Gate、不进入 shadow 或 production。
- **implementation audit:** 运行中发现并修复两处明确性能问题：因子评分改为每只基金只计算
  自己的候选日期，匹配暴露改用 NumPy；`core/pure_indicator.py` 的已执行交易历史改为
  稀疏交易 delta 累计，保留账本、严格 next-real-NAV、费用和指标语义。聚焦测试通过；
  smoke 旧/新核心数值最大差约 `2.6e-12`，匹配暴露参数最大差约 `4.5e-13`。
- **artifacts:** `research_report.with_hash.json` SHA-256 为
  `09a85ec2f5697d915cc9f3e9b84e6c3d06612d5166973650c61203d203e91cec`，其中报告内容哈希
  `report_sha256=0c1d779a254deb0a787c98af7ab90057be8af1012055fac3f5f0daacbcc7b7f6`；
  `fund_window_summary.csv=822eb774d13208fea16b5ad30511ef6be0aeaf78717a67565e47249f1b87b1d0`，
  `paired_summary.csv=0db11fcff304ce4539e2bb9a870e4869c5964dab2dc68a430d913975f7928a81`，
  `strategy_window_summary.csv=54bc5586aa34f453f0a700c19b28f8674a6595530b8ed8a8663a76e744c593d1`，
  `window_coverage.csv=29abf66cb2172e26d2963311053cd02d6f15f20caf318967c76a816e7d861e5d`。
  早期慢运行 `r01/r02/r03_sparse` 没有正式报告，只有输入清单/日志或未完成目录，不引用其数值。
- **residual risk:** `252` 天训练步长为完成 1,000 只运行而采用的低频探索设置，每窗只有
  `5` 个训练日期；本地 NAV 仍是未获 adjusted-NAV/source approval 的 research-only lane。
  本轮不构成正式回测、可迁移 Alpha、来源批准或生产授权，且未写入 `data/**`、`results/**`。

## 2026-08-23 Full-fund T/Python Indicator Diagnostic

- **confirmed:** 用户已澄清当前主线是“所有基金都跑一遍指标，做 T/Python”。本轮“全基金”按冻结的
  `D:\tmp\nav_expansion_20260822_r02\target_manifest.json` 定义，为 50 只目标基金；不把
  `data/fund_names.json` 的名称目录或整个本地 NAV 目录误称为本轮样本。
- **confirmed:** 使用 `scripts/pure_indicator_t.py` 的离线 `fetch_root` 路径重放同一 r02
  transport round，50/50 均完成；只读显式 `unit_nav`，共 236,002 条观察，未写入
  `data/**`、`results/**`、历史 NAV 或 factor cache。输出目录为
  `D:\tmp\pure_indicator_t_all_20260823\r02_all50`。
- **confirmed:** 50/50 均生成 `unit_nav.csv`、`indicators.csv`、`signals.csv` 及三档成本情景的
  ledger/portfolio；所有基金均达到 252 条观察的 warm-up baseline。质量状态为 `pass=49`、
  `blocked_leading_gap=1`；`121002` 的首段缺口为 62 天，按冻结规则排除该长首段但保留观测，
  未插值、未前值填充、未补零；50 只的最大内部缺口为 0 天。
- **confirmed:** 可读汇总为
  `D:\tmp\pure_indicator_t_all_20260823\r02_all50\fund_diagnostic_summary.csv`，
  manifest SHA-256 为
  `9d8102e07475258a29c34660680c5becf30696df6f7a77a2d49266a30e60a37c`，汇总 CSV SHA-256 为
  `201f5a433344de344d05ebf964a0e29d09efdd1020c3c61c3b3c6a6cf1f80cc6`。focused tests 为
  `22 passed`（`tests/test_pure_indicator.py`、`tests/test_candidate_t_strategy.py`）。
- **confirmed:** 输出固定 `nav_basis=unit_nav`；EFI、ADX、JDX 仅因 unit NAV 缺少成交量或高低价而
  标记为 unavailable/diagnostic-only。manifest 固定 `research_only=true`、
  `gate_unlock=false`、`optimization_allowed=false`、`shadow_allowed=false`、
  `production_allowed=false`。
- **blocked:** 该批次仍不构成 source approval、source-truth admission、正式收益结论或 Gate
  解锁；r02 source-truth audit 仍为 `ready=0/50`，`121002` 的 62 天缺口也仍需单独处理。

## 2026-08-23 Full Local NAV Inventory T/Python Run

- **confirmed:** 用户进一步明确目标是正式本地 NAV inventory 全量运行，或至少保留对应模块 Top10；
  因此 50-target transport batch 不再作为“全量”定义。本轮正式 inventory 以既有 screening
  catalog 为边界：2,441 条基金记录、2,435 个 CSV、6 个缺失 CSV。
- **confirmed:** 使用 `core.pure_indicator` 的固定指标和信号层对 2,441 条记录逐只处理，输出目录为
  `tmp/pure_indicator_t_full_inventory_20260823/r01`。最终 `processed=1,984`、`blocked=457`；
  处理成功的序列共 3,624,421 条观察，质量为 `pass=1,982`、`blocked_leading_gap=2`，最大内部
  缺口为 0 天，16 只没有达到 252 条 warm-up baseline。
- **confirmed:** 1,977 只使用 legacy `nav` 列并明确标记
  `legacy_nav_alias_not_proven_unit_nav`；仅 7 只使用无混合的显式 `unit_nav`。451 只因源文件
  同时含 `acc_nav` 而阻断，6 只因 CSV 缺失而阻断；没有静默删除、混用或补齐这些输入。
- **confirmed:** 全量汇总为
  `tmp/pure_indicator_t_full_inventory_20260823/r01/fund_diagnostic_summary.csv`，数据覆盖
  Top10 为
  `118001,161118,003984,005660,006392,159825,159852,202001,040001,000001`，该 Top10
  仅按数据覆盖/质量排序，不是收益或选基排名。manifest SHA-256 为
  `31f53346df8206c16671c2a8257477f5e9f04b869a81e58c776606c6a978ccf5`，汇总 CSV SHA-256 为
  `71f70d9c19a5cb62c92a405fa51421abe03d2915fba4257b34d6b55aa2e0468b`。
- **confirmed:** 逐只文件、哈希、字段、行数和 2,441 条 catalog 覆盖检查全部通过；固定
  `research_only=true`、`gate_unlock=false`、`optimization_allowed=false`、
  `shadow_allowed=false`、`production_allowed=false`，未写入 `data/**` 或 `results/**`。
- **blocked:** legacy `nav` 不能在后续报告中称为已证明的显式 `unit_nav`；457 只的阻断原因和
  1,977 只 legacy basis 已写入汇总，不能据此生成正式收益结论、来源批准或 Gate 解锁。

## 2026-08-23 NAV r02 Offline Audit Cutpoint

- **confirmed:** 输入 round 为 `D:\tmp\nav_expansion_20260822_r02`，manifest hash 为
  `f1004daa5944dc6124fe96151d22845d34bcd9a1f3d7c7566235a495b6496f05`，stable evidence hash 为
  `8ce945fe459e6b590261c67e2029663340099be4ff3a8900d4f48628ad18ff8e`；原始 round 状态仍为
  `HARVEST_COMPLETED_NO_ADMISSION`，research-only/Gate/production 控制未改变。
- **confirmed:** 对 50 个已冻结 body 按 manifest 的 `javascript_assignments` parser 重解析，
  结果为 `INTERFACE_EXPLICIT_OBSERVED=50`、`unit_nav=236002`、响应哈希与 index 计数全匹配；
  无重复日期、无非递增日期、无非有限或非正值。
- **blocked:** `121002` 的最大日期间隔为 62 天；不能插值、前值填充、补零或用文件名/手工元数据绕过。
  该 endpoint 只证明声明 parser 下的 code/field observation；fund name/share class/manager、
  publication/visible as-of、完整覆盖/事件规则和许可证仍为 UNKNOWN。
- **confirmed:** 离线 comparator 在新输出目录
  `D:\tmp\nav_expansion_20260823_r02_comparison_replay` 重放成功，comparison hash 与既有 r02
  比较一致，下一动作仍是解析/审计而不是重复同一路由抓取。

## 2026-08-23 Missing NAV Repair And T Run

- **confirmed:** 针对正式本地 inventory 中缺失 CSV 的 6 只基金
  `026207,026247,026292,026439,026647,026704`，使用固定 manifest
  `D:\tmp\nav_missing_repair_20260823_r01\target_manifest.json` 做了一轮有界、无登录的
  `fund.eastmoney.com` transport harvest。manifest SHA-256 为
  `e88087af2848a345cf8527fde8a061bb900debcd08062b6b814fe6772bfdb219`；6/6 HTTP 200、
  host verified、response hash verified、`INTERFACE_EXPLICIT_OBSERVED`，fetch records SHA-256
  为 `daeaf41494350defd7529824257cc2ddfe4929f731fc5ff8f99889ef28aac841`，stable evidence
  SHA-256 为 `35c205ab5cba50ca154612fc1f23ba245f8f0e31fc84d721ac50cce613e1df5`；interface
  observations JSONL SHA-256 为 `70125c42d4a1839b4480c6044cad80516d96853c17042b7b50567fb1383ffdbb`，
  index SHA-256 为 `28c0d255a6c36f25609b638c985685878ffa03f451276832faf99c7a527ade88`。
- **confirmed:** 声明 parser 仅读取 `Data_netWorthTrend` 的显式 `unit_nav`，共获得 626 条
  观察；逐只 staging 行数/覆盖/最大缺口为：`026207` 129（2026-01-16..2026-08-21，
  11 天）、`026247` 65（2026-04-30..2026-08-20，8 天）、`026292` 87（2026-02-10..2026-08-20，
  14 天）、`026439` 126（2026-02-11..2026-08-21，11 天）、`026647` 134（2026-01-28..2026-08-21，
  11 天）、`026704` 85（2026-03-27..2026-08-20，7 天）。没有插值、前值填充、补零或混入
  `acc_nav`/`adjusted_nav`。
- **confirmed:** 临时 staging CSV 和 sidecar 仅写入
  `D:\tmp\nav_missing_repair_20260823_r01\staging`，staging manifest SHA-256 为
  `f9c91c651f345039ece38f5c223e5baf52ed272172aa95a50a7cc1ede188ff58`；没有写入
  `data\historical\nav`、`data/**`、`results/**` 或 factor cache。
- **confirmed:** 与既有 `D:\tmp\nav_expansion_20260822_r02\fetch` 的离线比较输出为
  `D:\tmp\nav_missing_repair_20260823_r01_comparison\round_comparison.json`，comparison
  SHA-256 为 `6aeb72160c2793516523e4283f39647f9568f0322b968d1360a9f72794f68d8b`，状态为
  `NO_TRANSPORT_IMPROVEMENT`；比较器下一步是身份、字段语义和 as-of 覆盖复核，不是提升
  来源资格或重复抓取。
- **confirmed:** 使用 `scripts/pure_indicator_t.py --fetch-root` 对这 6 只重跑 v1 T 指标链，
  输出为 `D:\tmp\pure_indicator_t_missing_repair_20260823_r01\six_missing`，run manifest
  SHA-256 为 `637811384ef39298a8960aeecbf3217a7678526a1d36ef744adcae551b96704b`；6/6 生成
  `unit_nav.csv`、`indicators.csv`、`signals.csv` 及三档成本情景 ledger/portfolio，输入列
  严格为 `date,unit_nav`。6 只自身历史质量均为 `pass`、内部缺口均为 0，但均少于 252 条
  warm-up，`baseline_ready_start` 均为空，不能据此作成熟基线或收益结论。focused tests 为
  `22 passed`。
- **blocked:** 本轮只证明有界 transport、声明 parser 下的 unit-NAV 观察和研究指标可计算性；
  fund identity/share class、字段语义的完整证明、publication/as-of、完整 coverage/event
  规则、license/source approval 仍未闭合。正式 inventory 的 6 个 CSV 仍未补入正式 NAV 目录，
  不得据此宣称全量正式数据已补齐、source-truth admission、正式收益结论或 Gate 解锁；控制仍为
  `research_only=true`、`gate_unlock=false`、`optimization_allowed=false`、
  `shadow_allowed=false`、`production_allowed=false`。

## 2026-08-23 Research-only Merged Full-Inventory Diagnostic

- **confirmed:** 将上述 6 只研究性 T 结果作为临时 overlay 合并到原始 2,441 条 inventory
  汇总；只把 6 个 `CSV_MISSING` 行的 `diagnostic_status` 改为 `processed`，保留原有
  `screening_status=BLOCKED` 与 catalog block reasons。非修复的 2,435 行逐行保持一致。
  合并输出仅位于 `D:\tmp\pure_indicator_t_full_inventory_20260823_research_merged_r01`，
  未覆盖原始 `tmp/pure_indicator_t_full_inventory_20260823/r01` 产物。
- **confirmed:** 合并诊断计数为 `processed=1,990`、`blocked=451`；新增研究性观察 `626` 条。
  修复后的 6 只均为 `unit_nav`、历史质量 `pass`、内部缺口 `0`，但均少于 252 条 warm-up；
  合并后 processed 行质量为 `pass=1,988`、`blocked_leading_gap=2`，未达到 warm-up 的为 `22`。
  451 个剩余诊断阻断均为 `ValueError:FORBIDDEN_SOURCE_COLUMNS:acc_nav`。
- **confirmed:** 合并 summary SHA-256 为
  `ea91529b96bf0b616960f5b58cc0ba3b087f874f385c404d0869f0f67776730a`，Top10 CSV SHA-256 为
  `34f43276762e34f8ecd49c79e7e376208715a7891a791928ddae02edeffb3cb8`，merge manifest SHA-256 为
  `0e615338bea00276acf3f9a265293317ecd6087ff26c736fcab5244f432b693f`。Top10 仍为
  `118001,161118,003984,005660,006392,159825,159852,202001,040001,000001`，仅按数据覆盖/质量排序，
  不是收益或选基排名。
- **blocked:** source review packet 仍为 `NOT_READY`；这次合并不构成 source approval、正式 NAV
  admission、正式收益/回测结论或 Gate 解锁。`research_only=true`、`gate_unlock=false`、
  `optimization_allowed=false`、`shadow_allowed=false`、`production_allowed=false` 保持不变；
  未写入 `data/**`、`results/**`、正式 NAV 目录或 factor cache。focused tests 仍为 `22 passed`。

## 2026-08-23 Fund Universe Reconciliation

- **confirmed:** `2,441` 不是市场全量，而是本地 NAV inventory 的边界：`data/historical/nav`
  中有 `2,435` 个 CSV，另有冻结 local catalog 中的 6 个缺失代码
  `026207,026247,026292,026439,026647,026704`。`data/fund_names.json` 有 `27,186` 个代码，
  但它是历史/份额名称目录，不能直接解释成用户所说的当前 `5,000` 只 universe。
- **confirmed:** 按项目 AKShare 文档定义的 `fund_open_fund_rank_em(symbol="全部")` 做一次只读
  候选名册对账，当前返回 `20,173` 个唯一代码；其中 `17,826` 不在本地 catalog，`17,832`
  没有本地 NAV CSV；本地有 `94` 个 NAV/catalog 代码不在当前排行名册。该接口结果仍只是
  supplier/aggregator candidate list，不是官方身份、NAV 语义、许可证、source approval 或 Gate 证据。
- **confirmed:** 对账产物仅写入
  `D:\tmp\fund_universe_reconciliation_20260823_r01`。缺失候选 CSV SHA-256 为
  `968d6f6a74b2067c340eb9a24668f7f7a90462a28c54b7ad2df117f63e924cb5`，对账 manifest SHA-256 为
  `5865bc19f2074fe9b8ebfefb4db04eddaf26f9a6117d3732d169b99f7417d146`。这不是对用户所说的 5,000
  只做最终认定。
- **pending:** 在用户确认“5,000”对应的来源、产品范围（开放式/场内 ETF/货币/FOF/份额类别）和
  as-of 日期前，不把 `20,173` 或 `27,186` 静默替代成目标 universe，也不按 `5000-2441`
  猜名单；确认后先冻结 exact code list，再补 NAV 和跑 T/Python。

## 2026-08-29 Fund Roster And Classification Closure

- **supersedes the pending action above for the current research snapshot:** `ak.fund_name_em()`
  returned `27,707` unique fund-code rows, including `5,693` rows explicitly typed
  `混合型-偏股`. The intersection with the current `ak.fund_open_fund_rank_em(symbol="全部")`
  response is exactly `5,032` unique codes; the same `5,032` codes are present in the
  `symbol="混合型"` response. The earlier `3,501` result was caused by incomplete
  `fund_rating_all` coverage, not by a missing 1,531-fund universe.
- **frozen current roster:**
  `data/research/fund_classification/rosters/akshare-current-20260829-r02/` contains the
  raw `fund_name`, `rank_all`, and `rank_mixed` responses plus
  `roster_all_exact_type.csv` and `roster_mixed_exact_type.csv`. Both exact rosters have
  `5,032` rows and unique codes; share classes are preserved independently (`A=2,294`,
  `C=2,271`, `other=467`). The roster code-hash is
  `0729d1e1df737e6267259dfc2b28959678a49cce1a2b22879445a68287006928`.
- **provenance boundary:** this is a current rank/type intersection whose count matches the
  requested `5,032`; historical membership at the original freeze/as-of date is not independently
  proven. The snapshot manifest records `membership_provenance=current rank/type intersection;
  historical membership date is not independently proven`, and remains
  `research_only=true`, `gate_unlock=false`, `production_allowed=false`.
- **classification batch completed:**
  `fund-classification-akshare-current-20260829-r02` in
  `data/research/fund_classification.sqlite` processed all `5,032/5,032` roster codes and
  finalized `complete=true`, `failed_count=0`. Latest classification statuses are
  `partial=4,752`, `unknown=276`, and `resolved=4`; no fund is silently treated as no exposure.
  The first-pass `103` empty-shape failures remain in the append-only failure history, while
  retry revisions classify those known AKShare empty structures as `unknown` and retain an
  error response hash/source snapshot. The finalized run manifest SHA-256 is
  `76aa918acdc1986d3137d1137d67d53aa7baac55bd128cd2e0f77048d8436433`.
- **resume and source handling:** `scripts/classify_funds.py` accepts the frozen roster through
  `--roster-file` and requires explicit `--allow-current-fallback` for a roster that does not
  independently prove the historical target. The same `run_id` resumes previously written
  classifications; successful records are skipped and failed records are retried. The known
  AKShare `Length mismatch: Expected axis has 1 elements, new values have 17 elements` empty
  response is recorded as evidence-insufficient `unknown`, while other exceptions remain
  isolated failures.
- **verification:** SQLite `PRAGMA integrity_check` returned `ok`; the roster and latest
  classifications have no missing or unexpected codes; all classification/source response hashes
  are non-empty. Focused tests passed `22`, and Python compilation passed for the changed scripts
  and classifier. The old `fund-classification-akshare-current-20260829-r01` remains an
  incomplete historical attempt and is not the primary current run.
- **policy-model boundary:** the official policy red-head audit remains the controlling gate
  (`410` red-head, `90` non-red-head out of `500`, decision version
  `official-policy-red-head-v1`). This fund-roster/classification run did not call Luna; only
  red-head materials may enter the official `ai-pixel.online/v1` / `gpt-5.6-luna` lane. No
  production factor, trading ledger, Gate unlock, or buy amount was changed.

## 2026-08-23 Refreshed V1/V2/V3 Stable-cohort T Research

- **confirmed:** 本轮“全量”指当前已冻结且可运行的 `1,984` 只 NAV 目标，不等同于市场约
  `5,000` 只基金。40 个有界刷新批次全部 verified、0 失败；研究输入只形成
  `D:\tmp\research_nav_refresh_v3_20260823` 下的临时 unit-NAV overlay，未写入
  `data/historical/nav`、`data/**`、`results/**` 或 factor cache。三种策略均保留全部
  `1,984` 只逐基金目录和逐基金结果。
- **confirmed:** 等权聚合不再对所有基金做硬交集。`select_stable_cohort` 取“最新且至少有
  95% 基金实际观测到的 NAV 日期”，选中 `2026-08-20`；实际观测该日的基金为
  `1,959/1,984=98.7399%`，只将这 1,959 只用于等权汇总，另 25 只只从聚合排除、逐基金结果
  仍保留。聚合窗口再对 cohort 做严格日期交集，不插值、不前值填充、不补零。
- **confirmed:** 原全量硬交集为 119 个真实 NAV 观测日（`2025-11-28..2026-07-10`），
  主要被少数基金的旧尾部拖短；稳定 cohort 将共同窗口延长至 148 个观测日
  （`2025-11-28..2026-08-20`）。起点仍由 cohort 内较新基金的成立/首个可用观测限制，
  不是多年历史窗口；“观测日”是实际共同 NAV 行，不是通过日历补齐的天数。
- **confirmed:** 固定指标层只读显式 `unit_nav`，以 252 条可用观测作为 `baseline_ready` warm-up；
  使用实际观测行计算 EMA/MACD、RSI、ROC/momentum、Bollinger 和波动/回撤诊断，缺失不填充。
  EFI、ADX、JDX 等需要成交量或高低价的指标不参与可交易动作。信号日后的第一条真实 NAV
  才成交，禁止同日成交和未来数据泄漏。
- **confirmed:** 三种策略原理：
  - v1（`trend_confirmed_mean_reversion_t_v1`）：趋势（EMA12/26、MACD 及其 signal）、
    动量（ROC12、20/60 日 momentum）和均值回归（RSI14、Bollinger z）组成固定分数；达到
    `+3` 买入、`-3` 卖出，否则持有。
  - v2（`trend_confirmed_mean_reversion_t_v2`）：在候选 v1 的趋势/动量多数/超买超卖规则上，
    增加 RSI50、20/60 日波动率比较、252 日 momentum 三个加减分；可选的波动率缩放买入预算
    不是本次 base-cost 结果的必要条件。
  - v3（`dip_accumulation_no_sell_t_v3`）：60 观测日回撤达到至少 5%，且 RSI14≤35 或
    Bollinger z≤-1 时触发；每次用剩余现金的 25% 买入，永不卖出，专门作为“逢低买入、不操作卖出”
    基线候选。
- **confirmed:** 汇总同时计算三类结果：策略、同一 cohort/窗口从第一条共同真实 NAV 买入并持有、
  全程现金。base-cost 结果如下；`pp` 为百分点，不是倍数：

  | 策略 | 策略收益 | 买入并持有 | 超额 |
  | --- | ---: | ---: | ---: |
  | v1 | 2.84% | 27.70% | -24.86pp |
  | v2 | 6.04% | 27.70% | -21.65pp |
  | v3 | 29.35% | 27.70% | +1.66pp |

- **confirmed:** 结果索引为 `D:\tmp\research_nav_refresh_v3_20260823\comparison_summary.json`；
  v1/v2/v3 详细报告分别位于 `reruns\v1\stable_cohort_v1\research_report.json`、
  `reruns\v2\stable_cohort_v2\research_report.json`、
  `reruns\v3\stable_cohort_v3\research_report.json`。结论只能是：在这段短窗口和这套
  unit-NAV 研究口径下，v1/v2 明显跑输买入并持有，v3 小幅跑赢；不能外推为稳定 Alpha 或生产策略。
- **blocked:** 当前仍未证明完整基金身份/份额类别、NAV 字段语义、as-of/coverage、许可证或正式
  source-truth admission；不得用这次结果解锁 Gate、优化参数、shadow 或 production。若要扩展到
  用户所说的约 5,000 只，必须先确认 universe 的来源、产品范围和 as-of 日期，再冻结 exact code list。

## 2026-08-23 V4 Dip-reversal Sell Research

- **confirmed:** `core/candidate_t_strategy.py` 新增固定候选
  `dip_reversal_sell_t_v4`，`scripts/pure_indicator_t.py` 支持 `--strategy v4`；规则只使用
  当日及此前指标：60 观测日回撤≤-5% 且 RSI14≤35 或 Bollinger z≤-1，再要求 MACD 上穿确认后
  下一条真实 NAV 建仓；高位 RSI14≥65 或 Bollinger z≥1 且 MACD 下穿确认后，下一条真实 NAV
  卖出全部持仓。每次买入剩余现金 25%，不使用未来数据，不做参数拟合。
- **confirmed:** focused tests 为 `33 passed`，Python 编译检查通过。最终 replay 目录为
  `D:\tmp\research_nav_refresh_v3_20260823\reruns\v4_retry\stable_cohort_v4`，覆盖逐基金
  `1,984/1,984`、稳定 cohort `1,959`、148 个共同真实 NAV 观测日；每只基金均生成 9 个结果文件，
  base-cost 共执行买入 `1,720` 次、卖出 `1,407` 次，分别有 `1,193`/`979` 只基金实际发生买入/卖出。
- **confirmed:** v4 base-cost 稳定 cohort 结果为策略收益 `1.6982%`、买入并持有 `27.6972%`、
  超额 `-25.9990pp`；期末策略值约 `106,491`（以 100,000 初始资产计），策略最大回撤
  `-1.9112%`，卖出胜率 `72.6688%`。zero-cost/stress-cost 结果也没有改变“明显跑输买入并持有”
  的结论。
- **confirmed:** v4 报告位于
  `D:\tmp\research_nav_refresh_v3_20260823\reruns\v4_retry\stable_cohort_v4\research_report.json`。
  与 v1/v2/v3 的比较仍须以同一 stable cohort、同一窗口和同一 cost scenario 对齐；v4 的低回撤
  不能解释为预测准确或可实现的无风险收益。
- **blocked:** 本轮只证明固定指标规则在当前短窗口可执行；未证明长期 OOS、交易可实现性、NAV
  source-truth 或生产权限。不得据此继续调参挑选更高收益，也不得解锁 Gate、shadow 或 production。

## 2026-08-23 V4.1 Earlier-entry / Trend-preserving Research

- **confirmed:** `core/candidate_t_strategy.py` 新增固定候选
  `dip_reversal_sell_t_v4_1`，`scripts/pure_indicator_t.py` 支持 `--strategy v4.1`。v4.1 保留
  60 观测日回撤≤-5% 且 RSI14≤35 或 Bollinger z≤-1 的低位条件；入场确认改为 MACD 柱线较前一日改善，
  每次买入剩余现金 50%。退出改为 RSI14≥70 或 Bollinger z≥1.5，且 MACD 柱线连续两日走弱后卖出全部持仓。
  仍严格使用信号日后的第一条真实 NAV，不填补缺失、不使用未来数据；规则在跑批前冻结，未按结果事后调参。
- **confirmed:** 聚焦测试 `36 passed`，Python 编译检查通过。使用同一 overlay 和 stable cohort 全量重放，
  目录为 `D:\tmp\research_nav_refresh_v3_20260823\reruns\v41\stable_cohort_v4_1`，覆盖逐基金
  `1,984/1,984`、稳定 cohort `1,959`、148 个共同真实 NAV 观测日；每只基金生成 9 个结果文件。
- **confirmed:** v4.1 base-cost 稳定 cohort 收益 `9.0656%`、买入并持有 `27.6972%`、超额
  `-18.6316pp`；期末策略值约 `113,257`（以 100,000 初始资产计），最大回撤 `-8.8953%`，
  卖出胜率 `65.5919%`，交易次数 `35,246`（卖出 `16,717`）。相比 v4，收益提高约 `7.37pp`，
  但最大回撤扩大约 `6.98pp`，交易次数约为 `11.3` 倍。zero-cost/base-cost/stress-cost 收益分别为
  `9.6593%/9.0656%/8.4742%`，高换手使成本影响明显增加。
- **confirmed:** v4.1 报告位于
  `D:\tmp\research_nav_refresh_v3_20260823\reruns\v41\stable_cohort_v4_1\research_report.json`。
  这次优化改善了 v4 的低仓位和确认滞后，但仍跑输买入并持有，且风险和换手更高；不能解释为稳定 Alpha、
  高低点预测能力或可实现的生产收益。
- **blocked:** v4.1 仍只有当前短窗口的研究证据，未证明长期 OOS、交易可实现性、NAV source-truth 或
  生产权限；不得据此解锁 Gate、shadow 或 production，也不应继续在同一窗口反复调参。

## 2026-08-23 V4.2 Confirmed Swing Valley/Peak Research

- **confirmed:** `core/candidate_t_strategy.py` 新增 `dip_reversal_sell_t_v4_2`，
  `scripts/pure_indicator_t.py` 支持 `--strategy v4.2`。最终规则为：候选点必须是过去 10 个真实观测中的
  严格局部极值；谷底还需在候选日满足 60 日回撤≤-5% 且 RSI14≤35 或 Bollinger z≤-1，峰顶需满足
  RSI14≥65 或 Bollinger z≥1；候选点后连续 3 个真实 NAV 同向移动且累计幅度至少 5% 后才确认，
  信号日后的第一条真实 NAV 执行。买入使用全部剩余现金，卖出全部持仓；买入后至少间隔 10 个观测、
  卖出后至少间隔 20 个观测才接受相应交易信号。全程不填补缺失、不使用未来数据。
- **confirmed:** 初版 `1.5% + 2 个观测`确认在同一输入上产生 `65,302` 次交易，未达到低频目标，
  该目录 `reruns\v42\stable_cohort_v4_2` 仅保留为诊断产物；随后按事前定义的明确摆动/低频约束收紧，
  最终 replay 目录为 `D:\tmp\research_nav_refresh_v3_20260823\reruns\v42_strict\stable_cohort_v4_2_strict`。
- **confirmed:** 最终严格版专门测试 `39 passed`，Python 编译检查通过；覆盖逐基金 `1,984/1,984`、
  稳定 cohort `1,959`、148 个共同真实 NAV 观测日，每只基金生成 9 个结果文件。base-cost 稳定 cohort
  观察窗口内交易 `8,669` 次、卖出 `3,976` 次，约为每只稳定 cohort 基金 `4.4` 个动作（约 `2.2` 个
  买卖往返），低于 v4.1 的 `23,325` 次观察窗口交易。
- **confirmed:** v4.2 严格版 base-cost 收益 `12.5719%`、买入并持有 `27.6972%`、超额 `-15.1253pp`，
  最大回撤 `-11.3074%`，卖出胜率 `66.8280%`，全量结果交易 `11,666` 次（卖出 `5,372`）。
  zero-cost/base-cost/stress-cost 收益分别为 `12.9138%/12.5719%/12.2324%`。相比 v4.1，换手明显下降、
  收益提高约 `3.51pp`，但回撤扩大约 `2.42pp`；仍跑输买入并持有，不能解释为绝对高低点预测。
- **confirmed:** v4.2 严格版报告位于
  `D:\tmp\research_nav_refresh_v3_20260823\reruns\v42_strict\stable_cohort_v4_2_strict\research_report.json`。
  该结果只证明在当前短窗口下执行了“确认摆动 + 低频约束”的研究规则；未证明长期 OOS、交易可实现性、
  NAV source-truth 或生产权限。不得据此解锁 Gate、shadow 或 production。
- **handoff (2026-08-24):** 今日 v4.2 严格低频版本已收口；下一次继续时直接复用上述
  immutable 输入、逐基金 9 文件产物和 `research_report.json`，不重复抓取、扫描或重跑同一输入。
  明日优先做跨窗口/OOS 稳健性复核；保持规则和阈值冻结，不做参数寻优，不扩大 universe，仍保持
  `research_only=true`、`gate_unlock=false`、`production_allowed=false`。

## 2026-08-27 L3 Quality Baseline Freeze

- **confirmed (research-only, read-only):** 对现有 `data/reports/industry_raw_json`、
  `data/reports/industry_l3` 和 `data/factor/daily/industry_llm` 做了独立质量复核；原始
  q1 行业研报 `68,846` 条与 L3 成功结果 `68,846` 条逐条对齐，覆盖 `1,256` 个日期
  （2023-01-02..2026-08-14），聚合文件为 `1,256` 天 / `41,249` 行业行，未发现日期、
  记录或聚合计数缺口。
- **confirmed:** L3 error `0`、非法 direction `0`；全量方向为看多 `43,995`（63.90%）、
  中性 `23,110`（33.57%）、看空 `1,741`（2.53%）。最近 30 个 L3 文件为看多
  `54.67%`、中性 `42.44%`、看空 `2.89%`，未见持续性方向异常。
- **confirmed:** logic 缺失/非字符串 `0`，但有 `140` 条超过 20 字（0.203%）；signals
  超过 3 个 `1` 条（0.001%）。低置信度 `16,395` 条（23.82%）均为既定的
  `non_broker_or_unrated` 来源属性，不直接视为模型错误。
- **confirmed (research-only sample):** 按固定 seed `20260827` 从 `68,846` 条成功结果中
  抽取 `6,885` 条（约 10%）；样本 infoCode 排序哈希为
  `140432171590422108ff4c73549216d04df205dc2d2cbb71d42e0b0d29d080ca`。标题规则仅作
  独立初筛，不作金标准；筛出的 `37` 条规则方向完全相反样本经逐条语义阅读，未发现
  明确硬性方向误判。`0/6,885` 仅表示“明确硬错筛查率”，不等于真实全样本误判率。
- **limitation:** 当前没有 `6,885` 条样本的独立人工金标准，真实误判率保持 `unknown`；
  标题关键词规则与 L3 的一致率 `54.50%` 也不作为准确率，因为它无法处理行业语境、
  转折和供需方向反转。
- **decision:** 冻结上述数据范围、统计口径和限制作为 L3 research-only 基线；后续增量
  只沿用同一套覆盖/error/direction/logic/schema 检查，异常再定向抽查。保持
  `research_only=true`、`selection_eligible=false`、`gate_unlock=false`、
  `production_allowed=false`；本次不重写 L3 数据、不改因子注册表。

## 2026-08-27 Policy / Industry Increment Detection

- **confirmed (research-only, initial read-only detection; no network/no writes):** 对政策候选、v7
  结构化 claims、target normalization 和行业 raw/L3/聚合目录做了一次增量检测。
- **policy:** 当前候选文件为 `468` 条，JSON 解析、必需字段、重复 candidate_id 和日期格式均通过；
  相对既有 `2026-07-31` 日期基线新增 `1` 条（`2026-08-03`，农业农村部《关于对十四届全国人大四次会议第2355号建议的答复摘要》）。
  该条 `research_only=true`、`official_evidence=false`，已在独立增量研究探针中处理，但尚未进入 v7（`in_v7=false`），不能当作已生成的政策信号。
- **policy local preflight:** 该候选的 snapshot ID、HTTP `200`、原始正文哈希和 `PolicyDocument` 契约均通过；候选清单
  `published_at=2026-08-03` 与 HTML 正文/索引页的 `PubDate=2026-07-26` 冲突已由人工确认：以页面 `PubDate` 作为文档发布日期，候选/URL 日期仅作发现字段。
  时序冲突已闭合，成功探针生成 `22` 条 claims；首次旧凭据请求仅返回 `401`、无模型输出，不计入成功生成。
- **policy structured output:** v7 仍为 `20` 篇 / `199` 条 claims；JSON 解析、claim contract、重复 claim/document、
  direction 结构检查均通过，但 `target_status` 仍为 `temporary`（199 条）、`target_id` 非空为 `0`；normalization v2 为 `198` 条，命中子集 `154` 条。
- **industry:** 相对 L3 冻结日期 `2026-08-14` 仅发现 `2026-08-15` raw 文件，含 `q1_hits=0`、`q2_hits=1`；现有
  `industry_report_l3.py` 只消费 `qtype=1`，因此没有可进入当前 L3 的行业增量，也没有新增 L3、`industry_llm` 聚合或 `industry_heat` 文件。
- **decision:** 政策与行业增量质量层作为下游研究的前置层；一旦出现覆盖、时序、schema、error、direction
  或证据绑定异常，暂停后续研究并优先回到本层处理。政策新增候选即使已完成研究探针，也继续保持未晋升/research-only；
  行业 q2 按当前 L3 契约保留为边界记录；异常才定向抽查，不重复全量 10% 复核，不解 Gate。
- **policy single-candidate probe (research-only, 2026-08-27):** 已人工确认该候选页面明确的
  `PubDate/发布时间=2026-07-26` 作为文档 `published_at`；候选清单/URL 的 `2026-08-03` 保留为发现字段，
  不用于文档时序。使用固定 `gpt-5.6-luna`（OpenAI-compatible `https://speed.ai-pixel.online/v1`，
  prompt `official-policy-policy-claim-v7`）成功调用一次，生成 `22` 条 claims；JSON、PolicyClaim 契约和证据位置
  均通过（`22/22` observed，`0` evidence mismatch，`0` validation error，方向 `positive=21/negative=1`）。
  目标仍全部 `temporary`、未归一化，不生成因子/信号，Gate 与 production 状态不变。密钥仅通过当前进程环境传入，
  不写入仓库、memory 或日志。
- **policy single-candidate spot check (research-only, 2026-08-27):** 按固定 seed `20260827` 对 `22` 条
  claims 按 10% 向上取整抽查 `3` 条（索引 `4/16/18`，含 `1` 条 negative）；三条证据区间均逐字对应原文，
  target/action/direction 未发现明显误判，样本误判为 `0/3`。该样本太小，真实全量误判率仍为 `unknown`，
  不改变 temporary、Gate 或 production 状态。

## 2026-08-27 Policy / Fund Relation Demo Bias Closure

- **confirmed (research-only, no network/no model calls):** 已完成政策候选与基金 NAV 关系 demo 的
  偏差修复；产物为 `data/raw/policy/official/research_probe/official_policy_gpt56_luna.v8.relation_demo.json`
  及其同前缀的 daily/events CSV。该 demo 只用于暴露数据和时序缺口，不是正式收益验证。
- **confirmed:** demo 现在只从事件日之后的第一条可用 NAV 进入收益计算，所有基金使用同一事件入口日；
  强度阈值只使用此前事件，事件窗口重叠时排除；失败/证据不一致记录不进入日聚合；强度按文档归一化；
  未命中目标保持 `null`；没有共同且已证明的累计 NAV 口径时不启用主统计。
- **confirmed (local snapshot):** v8 有 `132` 条记录，其中 `109` 条 completed、`104` 条质量可用、
  `23` 条失败，累计 `967` 条 observed claims，形成 `56` 个事件。`analysis_eligible_event_count=0`；
  当前结果不能解释为政策因子收益、基金暴露收益、Alpha 或因果关系。
- **blocked:** 56 个事件的模型 `available_at` 均在 `2026` 年，不能伪装成 `2021` 年已知信号；当前
  基金池/持仓只有静态代理，没有按事件日重建的历史 membership/as-of；农业组与对照组也没有共同且
  已证明的 total-return NAV 口径。当前 v8 仅覆盖 `2021-08-27..2021-12-17`，不等于五年政策语料。
- **decision:** 保持 `research_only=true`、`selection_eligible=false`、`gate_unlock=false`、
  `production_allowed=false`。渠道恢复后只能按固定范围低并发补齐 `23` 条失败记录，并保存
  `published_at/public_available_at/extracted_at/signal_available_at`；若没有历史实时提取记录，
  补做结果只能作为事后关联研究，不能进入历史回测信号。
- **next data requirements:** 先取得带 `valid_from/valid_to` 或等价披露/可用日期的历史基金池与持仓，
  纳入当时存在但后来清盘/合并的基金；再统一两组 NAV 字段、语义、来源和哈希。所有门槛通过前继续保持
  `analysis_eligible_event_count=0`，不调参、不解 Gate、不进入 shadow/production。

## 2026-08-27 Policy Five-Year Retry Completion

- **confirmed (research-only):** 渠道恢复后，按 v8 原失败记录的精确 `candidate_id` 串行补齐 `23` 条；
  未重跑 `109` 条已完成记录，也未引入冻结候选集之外的新文档。重试产物为
  `tmp/policy_5y_backfill_20260827_r01/probe_failed_retry.v8.jsonl`，`23/23` JSON 解析成功、
  `23/23` completed、`22` 条 `validation_ok=true`，共 `259` 条 claims（`258` observed）。
- **quality boundary:** 重试集合中有 `1` 条证据绑定失配；对同一记录做的独立同配置重试仍复现该问题，
  因而保留 `validation_ok=false`、不手工改写证据，也不把它标为质量通过。问题文档为“农业农村部办公厅
  关于开展2021年全国乡村特色产品和乡村工匠推介工作的通知”。原 v8 中已有的质量问题一并保留；
  重试原始结果和专门证据重试结果均不覆盖。
- **merged research view:** 为 demo 生成每个候选一条记录的派生合并视图
  `tmp/policy_5y_backfill_20260827_r01/merged/official_policy_gpt56_luna.v8.retry_merged.jsonl`：
  `132/132` completed、`132` 个 candidate_id 唯一、`126` 条质量可用，`6` 条仍因验证/证据问题排除，
  `1290` 条 observed claims。原始 v8 append-only 文件保持不变。
- **derived/demo outputs:** 已基于合并视图重算 derived features（`1290` 条）与 target normalization（`1290` 条），
  并生成同目录的 relation demo；demo 为 `66` 个事件，严格条件下
  `analysis_eligible_event_count=0`。政策日期仍只覆盖 `2021-08-27..2021-12-17`，基金历史 membership/as-of、
  共同 total-return NAV 和历史信号可用时间缺口仍未关闭，不能解释为收益、Alpha 或因果验证。
- **verification/decision:** JSONL、candidate/claim 对齐、研究-only 标志和 demo 计数检查通过；相关测试
  `110 passed`（使用工作区可写 basetemp）。后续若政策层再出现异常，优先回到本层处理证据绑定/质量，
  再考虑 target 归一化和下游研究；继续保持 `research_only=true`、`gate_unlock=false`、
  `production_allowed=false`，不注册因子、不生成信号、不进入 shadow/production。

## Current TODO (canonical, 2026-08-30)

This is the only active execution queue. Dated handoffs and older TODO lists
below are historical evidence unless an item is explicitly promoted here.

### Scope and guardrails

- **confirmed:** 当前个人研究 lane 使用 AKShare 作为比较数据供应/聚合来源，
  不是官方或生产来源；NAV basis 只允许显式 `unit_nav`，不得混用 `acc_nav`、
  `adjusted_nav`，不得推断缺失语义。
- **superseded:** 官方来源身份、官方 as-of/coverage、许可证证明不再是当前个人研究
  lane 的准入标准；除非用户重新提出，不恢复旧的官方证据修复路线。
- **blocked:** `BACKTEST_CREDIBILITY_BLOCKED`、`gate_unlock=false`、
  `optimization_allowed=false`、`shadow_allowed=false`、`production_allowed=false`。
- **blocked:** QDII look-through repair 暂停；当前限制解除前不开始新的网络/API 采集，
  不生成未完成报告。

### P0 — January 2026 policy factor root-cause audit (next execution)

- **blocked:** 当前 2026 年 1 月政策因子不能作为有效因子或收益验证输入。已确认的原因层问题
  包括：旧存储汇总与当前 `tools/policy_mine.py::aggregate_daily` 在 `31/31` 天不一致，
  固定“研报聚合”项在旧结果中每日贡献 `1.09`；当前代码对 `neutral` 的非零分数没有零化；
  真实政策样本少且仅 `1` 条有五维因子；多数政策行业名无法路由到具体行业池；原日文件没有
  足够的原始文本/证据定位来独立确认分类。上述是已观察到的阻断事实，不把每一项都提前认定为
  唯一根因。
- **tomorrow first — diagnose only:**
  1. 冻结 31 个旧 JSON、相关输入文件和当前代码哈希，记录旧产物不得覆盖；
  2. 沿 `raw input → classifier/LLM output → daily JSON → aggregate_daily → rolling factor`
     逐层追踪，确认每个字段的生成脚本、版本、时间和是否存在原始证据；
  3. 对 `2026-01-06/08/09/22/27/30` 做逐字段重放，分别比较 `items`、真/假/拒绝计数、
     `policy_total_score`、`policy_composite_score`、五维值、研报项和行业路由；
  4. 用最小 fixture 分别复现：研报项污染、中性非零计分、缺五维回退、无目标映射、分类状态
     变化和旧/新聚合器口径漂移；确认是数据生成问题、代码问题、版本问题还是源证据缺失；
  5. 只输出根因审计和差异清单，不修改旧数据、不注册因子、不跑收益回测。
- **repair after root cause:** 为每个已证实根因先补失败测试，再做最小代码修复；新建版本化的
  2026-01 research view，保留旧 JSON 及其哈希，重新检查研报排除、中性语义、缺失维度、行业
  target 映射和原始证据绑定；任何无法闭合的项保持 `unknown`。
- **validation after repair:** 先完成 1 月全月重算与逐日对账，再扩展到多个事前冻结月份做时间切分、
  行业/基金分母、费用和暴露控制；只有分类质量、目标覆盖和跨窗口结果同时通过，才讨论因子
  研究。单月、少量事件或局部正收益不构成 Alpha、正式因子或 Gate 依据。
- **P0 done criteria:** 根因逐项有复现 fixture/输入哈希/代码定位；旧新输出差异可解释；新视图
  `research_only=true` 且 `gate_unlock=false`；没有未解释的研报注入、中性计分或目标映射漂移。

### Source approval route decision (2026-08-30)

- **confirmed (route triage):** 独立 Excel 窗口/截图/手工整理表只是展示或导出载体，不能单独
  证明数据源身份、字段语义、历史可见时间、覆盖完整性或许可证；本机只发现 Excel 快捷方式，
  未发现 Excel 进程及 Wind/Choice/iFinD/CSMAR/RESSET 的本地安装入口或运行进程。该盘点是
  主机诊断，不等于证明不存在远程或人工授权。
- **decision:** 回测 NAV 的首选路线是具备明确字段字典、授权条款、可重复 API/原始导出和版本
  标识的持牌数据库；最终仍须提交 source identity → field semantics → timing/as-of → coverage/events
  → license 的证据包，经独立复核后再单独重评 Gate。数据库若只提供 `unit_nav`/`acc_nav`，
  不能冒充 `adjusted_nav`；AKShare/Eastmoney 只作比较来源，Tushare 当前仍不是唯一总回报来源。
- **fallback:** 若没有合格数据库授权，才评估“官方单位净值 + 官方分红/拆分/转换事件 + 可复现总
  回报变换”；这是高成本候选路线。历史基金池则另走管理人/监管披露、生命周期和有效股票—行业
  映射路线，不能用 NAV 数据库替代。

### Local research persistence standard (2026-08-30)

- **implemented:** 新增 `docs/local_research_persistence_contract.md` 和
  `core/local_research_store.py`。本地数据库/API/Excel 导出统一按 acquisition round、attempt、
  immutable raw object、field fact、research view 五层登记；原始字节按 SHA-256 内容寻址，SQLite
  记录来源、版本、范围、字段、授权/许可证定位、解析器版本和输出哈希。
- **confirmed:** `tmp/` 只作为抓取/解析 scratch，不再作为事实源；持久化库默认位于
  `data/research/persistent_store/`（可用 `FINANCE_RESEARCH_STORE` 指向仓库外），并已加入 Git
  忽略。相同 source/version/实体/时间范围优先复用既有对象；新增字段优先新增 fact/解析器，
  只有原始对象或覆盖范围不足时才做增量采集。旧 `tmp` 产物没有来源、范围、字段和哈希闭环的，
  不自动迁移或升级。
- **verification:** 持久化库聚焦测试 `8 passed`，Python 编译、Ruff 和 `git diff --check` 通过；该实现
  只建立本地 research 资产，不改变 `BACKTEST_CREDIBILITY_BLOCKED`、source approval 或 Gate。
- **next:** 所有新采集适配器必须在保存结果前调用该契约；先用一个有明确来源授权的代表性 API/导出
  接入并验证增量复用，再考虑迁移已有研究数据。
- **decision (multi-source):** AKShare/Eastmoney 作为第一层 research acquisition/comparison
  源，官方管理人/监管资料负责历史 as-of 基金池证据，持牌数据库/API 或原始导出作为回测 NAV
  的首选候选；各源按独立 round、raw object 和 fact 保存，冲突只进入比较记录，不跨源拼接或
  以多数投票生成字段。新窗口/新字段先复用既有 raw object，只有覆盖不足才增量采集。
- **decision (bulk-first):** 不把逐只基金官网页面闭环作为全量启动前置条件；历史基金池先寻找
  按基金/报告期的批量结构化入口，官方单页只做代表性身份/语义锚点与争议核验。首轮采用少量
  基金和报告期的 route-family 试验，批量覆盖没有可审计增益就停止扩样；不能证明发布时间、
  可见时间或历史映射有效区间的记录继续保持 `unknown_scope`。
- **confirmed (research-only, 2026-08-30):** 固定试点清单中的 `000006/000017/000021/000522/002692`
  使用 `fund_portfolio_hold_em` 完成 AKShare 批量持仓首轮：`2024/2025` 共 `10/10` 次成功，
  每次 `40` 行、7 个字段；直接写入 `data/research/persistent_store`，round 状态为 `closed`。
- **confirmed (research-only, 2026-08-30):** 第二轮只补 `2026` 年度，`5/5` 次成功、每只 `20`
  行；同一范围重跑为 `0 fetch / 5 reused`，首轮重跑为 `0 fetch / 10 reused`。当前持久化库
  为 `2` 个 round、`15` 个 observation、`15` 个 raw object，`verify_errors=[]`。
- **boundary/next:** 这些是 AKShare/Eastmoney supplier research observations，不是官方历史可见性、
  `adjusted_nav` 或正式回测证据；下一步先做字段/季度覆盖审计和派生 fact/view，再决定是否扩到
  100 只或引入第二个官方/持牌来源，不使用官网逐页全量采集。

### Historical as-of fund-pool pilot

- **implemented:** The separate historical route, deterministic 100-fund pilot
  selector, official-evidence input contract, historical industry-mapping
  intervals, and as-of artifact writer are available in
  `core/historical_fund_pool.py` and `scripts/research_fund_pool_asof.py`.
- **decision rationale (research-only):** 补齐历史披露、生命周期和有效股票—行业映射的直接
  价值，是把“当前静态基金池”变成“当时可见信息下的历史基金池”：减少生存者偏差、未来信息
  泄漏和行业暴露错配，区分 `unknown`、无适用基金与已观察正暴露，并让后续基金级 IC/历史
  研究的分母、覆盖率和失败原因可审计。它不产生 Alpha，不修复 NAV 可信度，也不等同于
  source approval、正式回测资格或 Gate 解锁；如果目标只是当前静态比较，补齐它的边际收益有限。
- **cost/stop rule:** 该补齐需要逐轮保留原始证据、发布时间/可见时间、生命周期和映射版本，
  维护成本高且 Top-N、缺日期或未映射记录必须继续保持 `unknown_scope`。先只做固定 100 只
  试点；若覆盖审计不能显著减少未知项，就停止扩样，保留缺口报告，不进入基金级 IC。
- **next:** Supply immutable official manager/regulator disclosure rounds,
  lifecycle records, and historically verified stock mappings for the pilot.
  Run the fixed as-of coverage audit before expanding beyond 100 funds or
  treating any result as a backtest input.
- **blocked until evidence arrives:** No official historical harvest was done
  in the implementation run. Missing/late/Top-N/unmapped records remain
  `unknown_scope`; do not infer absence, use the current static THS dictionary,
  or downgrade to AKShare evidence.

### Completed handoff — all-fund T/Python indicator diagnostic

1. **completed:** 已按正式本地 inventory 完成全量纯指标诊断；后续复核优先使用上述
   `tmp/pure_indicator_t_full_inventory_20260823/r01` 汇总表，不重复抓取或扫描同一输入。
2. **completed (research-only):** 已基于刷新后的 `1,984` 只目标完成 v1/v2/v3/v4/v4.1/v4.2 逐基金重放，
   并以 `1,959` 只稳定 cohort 输出买入并持有/现金基准比较；v1-v3 优先使用
   `D:\tmp\research_nav_refresh_v3_20260823\comparison_summary.json`，v4 优先使用其
   `reruns\v4_retry\stable_cohort_v4\research_report.json`，v4.1 使用
   `reruns\v41\stable_cohort_v4_1\research_report.json`，v4.2 使用严格版
   `reruns\v42_strict\stable_cohort_v4_2_strict\research_report.json`，不重复同一输入的抓取或扫描。
3. **confirmed:** 诊断只用于观察指标可计算性、数据质量和缺失原因；不把成功计算提升为来源
   可信度、正式收益、因子晋级、回测权限或交易权限。
4. **pending:** 如需扩大“全基金”到其他本地 NAV 清单，必须先单独确认新的 universe 和 NAV
   basis，不得从目录扫描结果静默扩样。
5. **completed (research-only, 2026-08-24):** 已冻结该 1,639 只成熟 cohort 和
   `262/97/168` 切分，并完成固定 `v4.2` 多窗口复核；不抓取、不调阈值、不扩大 universe。
   买入并持有从 `2023-02-03` 开始至 `2026-08-19`，期末 `+53.23%`，最大回撤 `-28.14%`。
   该结果不得解释为稳定 Alpha、正式回测或交易建议。

### Current main — industry/factor formal OOS validation (completed 2026-08-26)

- **decision:** v5.2 核心暴露 + T overlay 已完成风险匹配多窗口复核；因后两个 OOS
  窗口的中位数增量和压力成本结果均为负，冻结为 research candidate，不再作为当前主线。
  行业/因子正式收益分布验证已完成；结果仍保持 research-only，不能解 Gate、进入 shadow 或
  production。下一步只保留 L3 质量观察和事前冻结的后续研究。
1. **completed (research-only, 2026-08-26):** 已完成多窗口、去重叠、IS/OOS、独立控制和
    费用档验证；详见上方 2026-08-26 cutpoint，结果未显示跨窗口、费用后稳定增量。
2. **confirmed (P1, 2026-08-29):** 本轮行业 L3 增量已完成并按审计规则 v2 通过；新增日期
   `2026-08-23..29` 无 issue，既有 `2026-08-21` 方向比例仅保留为 observation。后续继续观察
   新增日期，不重复全量 10% 复核，也不因单轮 IC 或回测结果升级权限。
3. **pending (P1):** 在时间切分、交易费用和有效暴露控制下检验 `rev_amt`、`net_signal`
   及行业 catalog 因子；保持 `candidate/untested/selection_eligible=false`，不写入基金级
   注册表或正式因子。
4. **guardrail:** 暂不扩大 NAV universe、不启动新的网络/API 采集、不进入生产；若后续要
   重开 v5.2，必须使用新的时间切分和事前冻结的趋势状态仓位规则。

### P0 — NAV strict research cohort

1. **pending (conditional):** 只有出现明确且有限的 route repair，且获得本轮采集授权时，才按最多
   50 只建立下一批 immutable transport round；先比较 manifest/round，再处理 admission，
   不重复请求已完成目标，不做无界抓取。
2. **pending:** 只有显式 `unit_nav`、历史/缺口/哈希标准全部通过的基金才可进入严格 cohort；
   旧 `nav` 不自动改名为 `unit_nav`，不插值、不前值填充、不补零。
3. **pending:** 严格 cohort 达到冻结数量后，按固定 v1、v1 增量/v2、预算版、买入并持有和
   空仓基准运行诊断，输出 IS/验证/留出期及 Top10 最好/最差基金原因；不得寻优或改阈值。

### P1 — Industry and factor research

1. **completed (research-only, 2026-08-26):** 已完成正式收益分布验证；不因流程完成或单轮
   结果升级权限。
2. **confirmed:** 当前 L3 增量审计已通过规则 v2；后续仅观察新增日期的方向分布、错误率、
   logic/schema 完整性和人工误判，不因单轮结果升级权限。
3. **pending:** 在时间切分和费用/暴露控制下继续因子/策略研究；`rev_amt`、`net_signal`
   及行业 catalog 因子保持 research-only，不晋级基金级注册表或正式因子。
4. **pending (P1):** 基于本地持仓快照基线，先补历史 `as-of` 可见性、完整股票→行业映射和
   暴露覆盖审计；覆盖不足的基金保持 `unknown`，未通过前不重算基金级 IC。
5. **deferred:** 东财码↔申万↔词典映射和行业日更例行化只在明确需要时处理；L4 双源对齐
   未获授权，不列入当前执行队列。

### Deferred and superseded lanes

- **pending (triggered only by corpus expansion):** 政策派生层从排除集重建后继续下一轮
  随机核验；当前语料已收官并按契约暂停。
- **superseded:** GLM-4-9B v2/Z1 探针复跑及 v2 人工复核已被 v7 契约和派生层结果取代；
  只有用户明确恢复该路线时才重新启用。
- **deferred:** 官方证据包、来源批准、真实回测、Gate 解锁、shadow/production 以及
  `data/**`、`results/**` 写入不属于当前待办；新的网络/API、回测或报告动作需单独的
  明确授权。

## Historical handoffs and evidence

Everything below this marker is retained for traceability only. Its dated
TODOs, “latest” labels, and old authorization statements do not override the
canonical queue above.

### Industry report lane (historical, last consolidated 2026-08-10)

- **用户口头授权研究 + 试点**；`data/**` 写入、历史回拉（2023-01-01 起）、
  每日增量、9B 历史全量（2026-08-10）、行业指数行情采集（2026-08-10）、
  行业因子挖掘（2026-08-10）已授权。未授权：L4 双源对齐、正式因子落地
  （用户决定等 L3 数据）、行业指数日更例行化。
- **量级实测**（东财 reportapi，18 个采样日）：行业研报 q1=30-72/天（峰值 119）、
  策略 q2=21-77/天、个股 q0 日常 8-26/旺季 274-576；全类别旺季合计 345-755。
  "每天几百份"只在全类别旺季成立，行业研报本身是几十/天。
- **字段语义已验证**：`count`=近 30 日滚动行业研报数（5 行业窗口对照，直接当 heat_30d）；
  `ratingChange` 3=维持/4=首次/空=无评级（189 条统计，无上调下调维度）；
  评级 `emRatingName` 四档 + `sRatingName` 11 词需映射；行业研报 0 看空评级。
- **9B 试点定稿**（GLM-Z1-9B-0414，SiliconFlow，70 条 × 3 轮）：
  L3 契约为**分类输出** `{direction, signals[≤3], logic}`，不做 0-10 打分
  （打分契约误判 20-30%，分数通胀；分类契约 10 条抽查 0 重大误判，达标）。
  L2 确定性兜底：rc 语义字典重写、非券商机构降权（conf=low）、report_kind 标题规则、
  不喂 count 防循环论证。成本：70 条 ≈2.6 万 input token、4 并发 ≈7 分钟。
- **L0 采集完成（2026-08-10）**：`data/reports/industry_raw_json/` 1318 天全覆盖，
  q1 行业 68,666 + q2 策略 43,789 = 112,455 条，0 hits 失配；东财限流（HTTP 567）
  通过 3 并发+重试退避+断点续跑解决；脚本 `scripts/industry_report_fetch.py`。
- **L2 规则层完成（2026-08-10）**：`scripts/industry_report_mine.py` 输出行业热力
  日频 1252 天/36,498 行（`data/factor/daily/industry_heat/`）+ 周频 189/14,136 行
  （`data/factor/weekly/industry_heat/`）+ 月频 44/4,749 行（`data/factor/monthly/industry_heat/`）。
  因子：report_count/org_count/bull_ratio/new_coverage_count/deep_count/top_broker_count/
  kw_bull/bear_count/heat_30d(API count)/heat_7d(7日占比)/heat_7d_z(60日z，稀疏行业
  60日报告<5 置 None)/heat_rank_pct(横截面)。过程修复：z 量纲 bug、稀疏行业门槛、
  周月聚合末值取行业最后出现日。
- **每日增量 + 前端接口完成（2026-08-10）**：`scripts/industry_report_daily.py`
  差集模式（扫 2023-01-01 起缺失日期→拉取→L2 全量重算），幂等可重跑；
  前端「政策因子」页新增「行业研报增量」按钮，点击即跑
  `POST /api/task/start/industry_daily`（任务注册在 `api/tasks.py` TASK_REGISTRY，
  不走 formal gate）。实测一次点击：补齐 0 缺失→L2 重算→9.4s done。
- **L3 9B 增量接入并首跑（2026-08-10）**：`scripts/industry_report_l3.py`
  按日断点续跑（infoCode 级去重，error 行自动重试），4 并发，输出
  `data/reports/industry_l3/{date}.jsonl`；`industry_report_daily.py --l3`
  追加到每日管道（任务接口 `?args=--l3`）。首跑 2026-08-10 共 47 条：
  47/47 JSON 合法、方向分布 看多 34/中性 11/看空 2、看空与中性样本抽查合理，
   耗时 ≈10 分钟。
- **行业指数行情采集完成（2026-08-10）**：东财板块 K 线主机 push2his 实测
  网络不可达（直连/代理/多 IP 均断，仅 reportapi/push2delay 可达），v1 改走
  同花顺行业指数（d.10jqka.com.cn 实测可达）。`scripts/industry_market_fetch.py`
  输出 90 个 THS 行业 × 871 天 = 78,390 行（2023-01-03..2026-08-07），
  `data/raw/market/industry_ths/{code}.csv`；映射 `data/reports/industry_ths_map.json`
  （研报 135 行业名 → THS 90 行业，归一化 73 + 人工别名 59，未匹配 3 个罕见名：
  互联网服务/冶钢原料/文娱用品）。冒烟验证：热力 TOP5 后 5 日 +0.18% vs
  BOT5 +0.34%（127 天粗窗口，仅证明对齐可用，非正式收益验证）。
- **行业截面因子挖掘两轮（2026-08-10）**：`scripts/industry_factor_mine.py`
  （17 因子×5/10/20 日 IC）+ `scripts/industry_factor_check.py`（分年度/补 0/组合）。
  结论：① 行业截面是**反转**主导——rev60（60日动量取反）20日 IC +0.069/ICIR 0.24，
  但分年衰减：2023 +0.118 → 2024 +0.080 → 2025 +0.066 → 2026 -0.024（信号可能失效）；
  rev_amt（量能变化取反）20日 +0.062 更稳（2026 仍 +0.030）。② 研报热度/机构广度
  补 0 后 10 日窗口弱正（IC 0.009-0.012、正IC率 54-58%、跨年较稳），单独用无戏；
  bull_ratio/kw_net 分年摇摆，不可用。③ 组合 rev60+研报与纯反转相当（无增量）。
  结果存 `data/factor/industry_ic/industry_factor_ic.json` + `industry_factor_check.json`。
- **反转因子修复诊断（2026-08-10）**：`scripts/industry_factor_fix.py` + regime 分析。
  结论：① rev60（60日反转）是**下跌期条件因子**——2024 上涨期 IC -0.027/下跌期
  +0.220，2025 上涨 +0.057/下跌 +0.101；2026 下跌期样本仅 n=24 不可定论。
  ② **rev_amt（量能反转 = -5日均额/60日均额）是全环境因子**：2023-2026 每年、
  上涨/下跌期 IC 全正（2026 衰减到 +0.006/+0.009 但未失效），选它做主因子。
  ③ 上涨期动量 IC 微弱（2024 +0.027/2026 +0.002），**无 regime 切换证据**，
  不做"上涨切动量"。④ 修复方案 = rev_amt 主用 + 市场 60 日趋势为负时叠加
  rev60（下跌期 IC 0.10-0.22）。结果存 `industry_factor_fix.json`。
- **9B 历史全量跑批进行中（2026-08-10 21:13 启动）**：
  `industry_report_l3.py --all --workers N`，断点续跑（infoCode 级，
  error 行自动重试），输出 `data/reports/industry_l3/{date}.jsonl`。
  并发历程：16（21:13 起，≈12-14 条/分）→ 24（2026-08-11 00:15 起，用户要求
  调大试水，看门狗托管自动升降 16..28）；32 并发实测限流 ≈4.5 条/分已弃。
  6.9 万条预计 ≈3 天。stdout 重定向后 Python 缓冲，日志看不到实时进度，
  以输出文件判断推进。中途停机重启（00:07 切换并发）会先重写含 error 行的
  日期文件（每日期仅补 1-2 条缺失 infoCode，正常）。  进度快照（2026-08-11 04:54）：已到 2023-02-22 区域（02-19/20/21/22 曾因
  沙箱启动环境产生 313 条 error，恢复后自动重试）；04:54 时 SiliconFlow API
  超时故障暂停中（看门狗 v4 等待恢复，恢复后自动继续）。
- **API key 落盘决策（2026-08-10）**：key 写入 `.env` 的 `SILICONFLOW_API_KEY`
  （gitignore 保护，不占用 `LLM_API_KEY`，政策任务智谱配置不受影响），
  跑批/看门狗重启时自动读取；取代原先"仅会话环境变量、不落盘"的约定。
- **跑批看门狗 v4（2026-08-11 04:54）**：`tools/watchdog_industry_l3.py`
  每 5 分钟检查；30 分钟无产出判定卡死 → kill + 重启（--all 幂等），锁文件
  防重复启动，重启从环境变量或 .env 读 key；电脑重启后运行
  `tools/start_l3_watchdog.ps1` 即自动断点续跑。并发自适应 16..28（步长 2）：
  卡死/error 率 >5% 降并发重启，连续正常 2 小时升并发重启，进程意外退出
  保持并发重启。每 30 分钟质检：检查最近 2 小时**新写入**文件（JSON 合法性/
  error 率 >3%/方向占比 <30% 或 >95%/logic 缺失 >30%），异常写
  `logs/l3_quality/{ts}.json` 并自动调用
  `codex exec -C <root> --skip-git-repo-check -s workspace-write` 让 Codex
  诊断修复（同一批文件只报一次）。v4 新增：① 卡死时先探测 SiliconFlow API，
  不可用则**暂停重启**进入等待（每 5 分钟重探，恢复后自动继续），避免无限
  重启循环；② 重启后 30 分钟宽限期，不误杀刚启动的进程；③ 20 分钟内最多
  重启一次；④ start_runner 清除 HTTP(S)_PROXY/ALL_PROXY 强制直连。
  故障记录（2026-08-11 00:30-05:00）：SiliconFlow API 超时故障（外部，30s 读
  超时），00:40 后无产出；旧 v3 看门狗把"无产出"误判为卡死，04:08-04:53
  每 5 分钟 kill+重启死循环（重启进程 3 秒内被杀，什么也干不了）；v4 上线后
  进入暂停等待。教训：① 跑批必须由看门狗（escalated 环境）启动，不能手动
  `--once` 在沙箱环境启动（沙箱网络限制导致 `unknown url type: https`
  批量失败，02-19/20/21/22 共 313 条 error，恢复后断点续跑自动重试）；
  ② error 率统计必须按"新写入时间"而非文件名尾部（旧 error 残留导致误降级）。
- **L3 聚合管道已通（2026-08-10）**：`scripts/industry_report_l3_agg.py`
  把 per-report direction/signals 按研报行业分类（emIndustryCode）聚合成日频
  `data/factor/daily/industry_llm/{date}.json`（net_signal/bull_ratio_llm/
  top_signals），幂等秒级。已验证 8 天/242 行业行。
- **架构解耦结论（2026-08-10）**：加东财行情源**不需要重跑 L3**——L3 提取
  只依赖研报文本，聚合只依赖研报行业分类，仅 IC 层读行情（现写死
  `data/raw/market/industry_ths/`）。加东财 = 新采集 + IC 脚本行情目录参数化 +
  重算 IC（秒级）；研报本身是东财分类，接东财指数按 emIndustryCode 直接对齐，
  比 THS 名称映射更精确。
- **待办（2026-08-10 更新）**：
  ① L3 全量跑批进行中（看门狗托管）；全量后补 11 条 error 行并重跑聚合脚本；
  ② 语义因子 IC 验证：行业 LLM net_signal × THS 收益（等 L3 攒够 1-2 个月截面）；
  ③ rev_amt 修复落地为正式因子：主用 rev_amt + 市场 60 日趋势负时叠加 rev60
  （用户决定等 L3 一起做）；
  ④ 正式收益分布验证（行情已就绪，多窗口/去重叠设计）；
  ⑤ L3 质量观察（方向分布与误判，随全量推进）；
  ⑥ 东财码↔申万↔词典 15 子集映射表；
  ⑦ L4 双源对齐（未授权）；
  ⑧ 半小时质检自动上报已上线（2026-08-11，logs/l3_quality/ + codex exec），
     观察首轮运行效果。
  方案文档 `docs/industry_report_factor_plan.md`。

### Policy raw-material lane (2026-08-08)

- **Historical backfill is paused.** Do not fetch dates earlier than
  `2024-01-01` unless the user explicitly reopens that work. The current
  personal research lane does not need a deeper crawl today, and no source
  bypass, login, cookie, POST, WAF workaround, or site-wide crawler is
  authorized.
- **Today's corpus is captured and retained:** the bounded MOA batch added
  `349` candidates covering `2024-01-05` through `2025-08-07`. The combined
  official raw lane now has `444` candidates and `515` immutable snapshots
  through `2026-08-03`; all checked records are HTTPS/HTTP 200, same-host,
  hash-consistent, unique by ID, `research_only=true`, and
  `official_evidence=false`.
- **Today's non-semantic processing is complete:** a title-only review split
  the `349` backfilled candidates into `232` reply/提案/建议-like records and
  `117` non-reply records. This is a review queue hint only, not a policy
  claim, label, score, or factor input.
- **Canonical acquisition route:** raw bodies live under
  `data/raw/policy/official/{source_id}/{sha256}.{ext}`. The fixed manifests
  are `official_snapshots.v1.jsonl`, `official_policy_candidates.v1.jsonl`,
  and `official_batch_failures.v1.jsonl` in that directory. The allow-list is
  owned by `core/official_policy_sources.py`; the MOA index route is owned by
  `core/official_policy_batch.py`; the only approved batch entry point for
  this lane is `scripts/harvest_moa_policy_batch.py`.
- **Layer separation is deliberate:** the official raw lane is evidence input
  for later extraction, while the legacy daily policy signal pipeline still
  reads `data/news/raw/YYYY-MM-DD.json` through `tools/news_fetch.py` and
  `tools/policy_mine.py`. Do not mix official HTML snapshots into
  `data/factor/daily/` or promote them to policy claims/factors in this phase.

### Official policy extraction probe (research-only, 2026-08-08)

- The fixed sample is complete: `20/20` documents were selected
  deterministically from the `117` non-reply candidates dated
  `2024-01-01` through `2025-08-07`. No earlier crawl was performed.
- The v2 probe used SiliconFlow through the OpenAI compatible interface:
  `provider=openai`, `base_url=https://api.siliconflow.cn/v1`,
  `model=THUDM/GLM-4-9B-0414`, `temperature=0`, `top_p=1`, and `top_k=1`.
  This configuration is historical evidence only. No automatic fallback or
  model switching is allowed; the API key is not stored in this repository
  or in memory.
- The user explicitly authorized a model switch on 2026-08-09. The fixed
  probe model is now `THUDM/GLM-Z1-9B-0414` (SiliconFlow, same
  `provider=openai` and `base_url=https://api.siliconflow.cn/v1`), with
  `temperature=0.6` and `top_p=0.95` per the SiliconFlow GLM-Z1
  reasoning-model guidance; `top_k` is no longer sent. The new manifest is
  `data/raw/policy/official/research_probe/official_policy_glm_z1_9b.v1.jsonl`.
  The Z1 rerun has not been executed yet (no API key was available in the
  environment at switch time).
- The v2 probe persisted `20/20` document-level records with unique IDs. JSON
  parsing succeeded for `17/20`; the three failures were two request timeouts
  and one truncated JSON response. The parsed output contained `69` candidate
  claims: `39` remained `observed` with evidence matching the normalized body
  exactly, while `30` were `ambiguous`. Thirteen model-provided evidence spans
  could not be located exactly in the original body and were not allowed to
  remain observed.
- The research-only review queue is
  `data/raw/policy/official/research_probe/official_policy_glm4_9b.v2.review_queue.v1.jsonl`
  (v2, GLM-4-9B). After the Z1 rerun is organized, its queue will be
  `official_policy_glm_z1_9b.v1.review_queue.v1.jsonl`; the v2 queue
  remains the current review surface until then.
  Its primary lanes are `processing_failure=3`,
  `evidence_binding_review=3`, `claim_contract_review=2`,
  `target_normalization_review=7`, and `empty_claim_set_review=5`.
- All probe claims currently have `target_status=temporary`; no target ID or
  fund/industry mapping is admitted. The fallback timing rules were applied:
  `effective_from` falls back to `published_at` with
  `effective_from_source=published_at_fallback` when no valid effective date
  is present, and `available_at` records the snapshot's actual
  `retrieved_at`.
- The automatic gate is `pause_expansion`: the v2 JSON success rate
  (`17/20`) is below the required `18/20` and the evidence-binding issue
  needs review. The Z1 rerun must reach `18/20` or better before the gate
  can be reconsidered. No policy
  signal, factor proposal, daily factor, backtest, or fund-selection result
  was created; `production_allowed=false` remains in force. This probe only
  evaluates structured extraction and evidence binding, not full policy
  semantic correctness.

### Official policy extraction probe v4 (research-only, 2026-08-09)

- **Contract v4 is locked and executed.** `PROMPT_VERSION` is now
  `official-policy-policy-claim-v4`; the model output contract changed from a
  plain JSON array to `{"document": {...}, "claims": [...]}`. Each claim keeps
  the 15 existing fields and adds `strength_score` (0-10; invalid values are
  cleared to null with a validation error and never auto-promote). The probe
  record adds a `document_extraction` block: `doc_number` (verbatim),
  `document_type` (文种, derived by the title-suffix rule in
  `core/official_policy_probe.py`, never by the LLM), `effective_from` /
  `effective_to` (ISO or null, with `effective_from_source` /
  `effective_to_source` markers), and `total_funding_value` /
  `total_funding_unit` (元/万元/亿元). Issuer, published date and URL still
  come from the snapshot/candidate manifests, not the LLM. A missing
  document block is recorded as `status=missing` with a validation error and
  does not block the manifest write.
- **Model and endpoint.** The fixed probe model is `gpt-5.6-luna` on
  `https://api.ai-pixel.online/v1` (OpenAI-compatible, `temperature=0.6`,
  `top_p=0.95`, no `top_k`). The API key is passed through the environment
  only and is never stored in this repository. The endpoint's chat interface
  was `503` repeatedly on 2026-08-09 (models list worked); it recovered and
  the run below was completed with the same key.
- **Explicit env-only overrides (research-only).** For the outage contingency
  the user authorized a trial model/endpoint switch. Two environment
  overrides exist and are recorded in every probe record (`config`, `model`,
  `extractor_version`): `PROBE_MODEL_OVERRIDE` and `PROBE_BASE_URL_OVERRIDE`.
  They are read from the environment only (never from files) and do not
  weaken the fixed default (`ProbeConfig()` still rejects any other
  combination). No override was needed for the successful run below; the
  `gpt-5.4-mini` / SiliconFlow probes during the outage returned `503`/`401`
  and were discarded.
- **Trial (3 docs).**
  `data/raw/policy/official/research_probe/official_policy_gpt56_luna.trial.jsonl`:
  `3/3` JSON success, `42` claims (`41` observed, `1` ambiguous), `0`
  evidence mismatches, `0` validation errors. Document blocks complete:
  `document_type` = 通知/通报/意见, `doc_number` and funding null (the MOA
  HTML bodies carry no 文号/金额), `effective_from` fell back to
  `published_at` with `published_at_fallback` markers, `strength_score` all
  within 0-10.
- **Full run (20 docs).**
  `data/raw/policy/official/research_probe/official_policy_gpt56_luna.v1.jsonl`:
  `20/20` JSON success (`100%`), `226` claims, all `226` `observed`,
  `0` evidence mismatches, `0` failed records, `2` records with
  `claim_contract_review` (model returned empty `implementation_stage` on two
  claims in one record and empty `scope` on one claim in another; those
  claims were dropped by the contract, so the records keep validation errors).
  `document_extraction` completed `20/20`; `document_type` = 18 通知 / 1
  通报 / 1 意见; `doc_number` null on all 20 (no 文号 in the HTML bodies);
  `effective_to` present on 1; funding present on 0.
- **Review queue.**
  `data/raw/policy/official/research_probe/official_policy_gpt56_luna.v1.review_queue.v1.jsonl`
  (v1 format unchanged): `claim_contract_review=2`,
  `target_normalization_review=18`; `signal_promotion_eligible=0`;
  `policy_signal_created=0`, `factor_proposal_created=0`,
  `production_allowed=0`, `research_only=true`.
- **Gate remains `pause_expansion`.** The plan's gate criteria (JSON
  `>=18/20` and zero evidence mismatches) are both met, but the formal
  `passed` condition also requires every record with an `observed` claim to
  have no validation errors; the two `claim_contract_review` records fail
  that, so the gate is honestly recorded as not passed. The v4 review queue
  is the next review surface. No policy signal, factor proposal, daily
  factor, backtest, or fund-selection result was created;
  `production_allowed=false` remains in force. The probe only evaluates
  structured extraction and evidence binding, not full policy semantic
  correctness.
- **v4 quality review (2026-08-09, re-derived from the v1 manifest).**
  Mechanism quality is high: `20/20` JSON parse, `226/226` claims
  `observed`, `0` evidence mismatches, `0` failed records, document block
  complete on `20/20`, `strength_score` non-null `226/226` in `3.0-10.0`.
  Semantic value is medium: `target_type=industry` on all claims but `0`
  targets match `_KNOWN_INDUSTRIES`; `168` unique targets are mostly
  addressees (各地 15 / 各省级农业农村部门 7 / 省级农业农村部门 6 / 各单位 3
  / 我部 etc.), and `strength_score` is compressed high (0-2 empty,
  histogram 7:76 / 6:40 / 8:39 / 5:34). `doc_number` null on all 20 (the MOA
  HTML bodies carry no 文号) and funding null on all 20 are consistent with
  the source content, not extraction failures. Claim count per document is
  uneven (`1` to `25`); the 2 low-claim documents and the 1-document with
  25 claims are the first review targets.
- **GitHub landscape research (2026-08-09).** Comparable projects found:
  `tuwang2020/AI-Policy-Expert` (LLM extracts 文号/生效-截止日期/申报对象/
  补贴金额, confidence tiers ≥85%/70-85%/<70% for human correction, four-way
  industry×scale×qualification×region matching) — validates the review-queue
  design; `skygazer42/Glyph` (vector+RAG + YAML rule engine for subsidy
  amount/eligibility + policy-element extraction); `BoussinesqJ/EcoPolicy-AI`
  (industries.yaml + per-region config + parser-per-source, supports the
  industry/region dictionary approach for target normalization);
  `guangxiangdebizi/China-Central-Policy-MCP` and
  `Yuhamixli/Law-Crawler-RPA-RAG-MCP` (authoritative sources, structured
  output, traceable evidence chains — aligns with verbatim evidence
  binding). Lessons: (1) industry/actor dictionaries plus human correction
  tiers are the industry norm for target normalization; (2) the 0-2
  strength band needs prompt calibration, which would change `record_id`
  and require a 20-doc rerun, so it is deferred; (3) low-claim documents
  need a re-review lane, deferred to keep review queue v1 format unchanged.
- **Post-processing improvement applied (no prompt change, no rerun).**
  `_build_claim` now classifies `target_type` deterministically:
  administrative-actor/addressee phrases (prefixes 各地/各单位/各省级/有关省/
  我部…, suffixes 部门/单位/机构/政府/委员会/部/厅/局/委…) are labeled
  `actor` instead of the `industry` default, and claims get `review_hints`
  when the target is an actor or when `strength_score >= 8` without
  `quant_value`. A simulation over the existing 226 claims labels `61`
  (`27%`) actor and flags `29` strength-over-weight claims. The rule applies
  to the next probe run only (record ids do not change, but the append-only
  manifest rejects duplicate ids, so the v1 file is left as-is). Added 4
  focused tests; the probe/triage/DSL suite is `36/36` green.

### Official policy extraction probe v5 (research-only, 2026-08-09)

- **v5 prompt iteration is locked.** `PROMPT_VERSION` is now
  `official-policy-policy-claim-v5`. The JSON contract (document block +
  15 claim fields + `strength_score`) is unchanged from v4; three prompt
  rules were added after the v4 quality review: (1) `strength_score` uses
  anchored bands `0-2=仅方向性表态 / 3-5=引导性要求 / 6-8=具体任务指标时限 /
  9-10=直接资金或强制约束`; (2) `target_raw` must be the policy object and
  must not be an addressee (各地/各单位/各省级农业农村部门/我部 …), with
  `target_status=unresolved` as the fallback; (3) the model now outputs
  `target_type` (`industry`/`actor`) and all string fields must be non-null
  (the first v5 trial emitted null `instrument/scope/implementation_stage`
  on 5 of 6 claims in one document, so the prompt was tightened and the
  trial re-run before locking). The deterministic actor rule in
  `_build_claim` remains as a fallback when the model omits `target_type`;
  bare 省级/市级/县级 prefixes were removed from it because they
  false-positive on 情况/结果/报告 deliverables.
- **Trial iterations.** `official_policy_gpt56_luna.v5.trial.jsonl` (first
  prompt draft: `2/3` JSON success, `1` transport `502` failure, `5` of `6`
  claims dropped in one document) and
  `official_policy_gpt56_luna.v5.trial2.jsonl` (final prompt: `3/3` JSON
  success, `43` claims, `42` observed, `0` evidence mismatches, `0`
  validation errors). The `502` was an upstream transport error, not a
  prompt issue; it did not recur on the final prompt.
- **Full run (20 docs).**
  `data/raw/policy/official/research_probe/official_policy_gpt56_luna.v5.jsonl`:
  `20/20` JSON success, `233` claims (`230` observed, `3` ambiguous), `0`
  failed records, `2` records with validation errors (evidence binding), `3`
  evidence mismatches. The `3` mismatches are all "invalid offsets": the
  model normalized punctuation (e.g. half-width commas) or concatenated
  phrases, so the strict verbatim binder correctly downgraded those claims
  to `ambiguous` — the binder was not weakened. `document_extraction`
  completed `20/20`; `document_type` = 18 通知 / 1 通报 / 1 意见; `doc_number`
  and funding null on all 20 (no 文号/金额 in the MOA HTML bodies); 1
  document (食物与营养发展纲要印发通知) returned `claims: []` (the 纲要 body
  is an attachment, not in the HTML — routed to `empty_claim_set_review`).
- **v5 vs v1 quality (same 20 docs).** Addressee-style targets dropped from
  `61/226` (`27%`) to `5/233` (`2%`) by the deterministic rule; the model
  itself now labels `18` claims `actor`. `target_type` is no longer
  uniformly `industry`. `strength_score` uses the full band: v5 histogram
  `{2:5, 3:4, 4:11, 5:24, 6:55, 7:78, 8:38, 9:17, 10:1}` vs v1's
  `{3:8, 4:17, 5:34, 6:40, 7:76, 8:39, 9:11, 10:1}` (v1 had no 0-2 scores).
  `review_hints` fire on `58` claims (strength `>=8` without `quant_value`
  and/or actor targets). Mechanism regression to review: v1 had `0`
  evidence mismatches vs v5's `3`; all three are punctuation-normalization
  cases caught by the exact-substring binder.
- **Review queue v5.**
  `data/raw/policy/official/research_probe/official_policy_gpt56_luna.v5.review_queue.v1.jsonl`
  (v1 format unchanged): primary lanes `target_normalization_review=17`,
  `evidence_binding_review=2`, `empty_claim_set_review=1`;
  `signal_promotion_eligible=0`, `policy_signal_created=0`,
  `factor_proposal_created=0`, `production_allowed=0`, `research_only=true`.
- **Gate remains `pause_expansion`.** JSON `20/20` meets the gate criterion
  but evidence mismatches (`3`) do not, so the gate is honestly recorded as
  not passed; the three mismatched claims are in
  `evidence_binding_review`. No policy signal, factor proposal, daily
  factor, backtest, or fund-selection result was created;
  `production_allowed=false` remains in force. The probe only evaluates
  structured extraction and evidence binding, not full policy semantic
  correctness.

### Official policy extraction probe v6 (research-only, 2026-08-09)

- **v6 supersedes v5 as the locked prompt.** `PROMPT_VERSION` is now
  `official-policy-policy-claim-v6`. The JSON contract is unchanged; two
  changes were made after the v5 full run. (1) The evidence instruction
  forbids skipping parenthetical insertions (`（以下简称“××”）`) and requires
  half/full-width punctuation to match the body character-for-character,
  offering "pick a shorter verbatim substring" as the escape hatch. Root
  causes of the v5 mismatches were verified against the normalized body:
  two concatenations across `（以下简称…）` and one paraphrase
  (`强化`→`加强`). (2) Bounded transport retry: `_make_siliconflow_chat`
  keeps `max_retries=0`, but `_process_candidate` now retries the chat call
  up to `PROBE_TRANSPORT_RETRIES=2` times with backoff for transient
  `5xx`/`APIConnectionError`/`APITimeoutError` failures only; JSON parse
  failures are never retried (hard failure per contract). Every record
  carries `transport_retry_count` (default `0`).
- **Evidence trial (2 previously-failing docs).**
  `official_policy_gpt56_luna.v6.evidence_trial.jsonl`: both 兽药计划通知 and
  产地市场通知 re-ran with the v6 prompt and bound `0` mismatches, all
  claims `observed`, `validation_ok=true` — the identified failure modes
  were fixed before the full run.
- **Full run (20 docs).**
  `data/raw/policy/official/research_probe/official_policy_gpt56_luna.v6.jsonl`:
  `20/20` JSON success, `231` claims (`230` observed, `1` ambiguous), `0`
  failed records, `19/20` validation_ok, `1` evidence mismatch. The single
  mismatch is a sentence-initial paraphrase in the 肥料监督抽查通知
  (标签标称生产企业 claim) — routed to `evidence_binding_review`. The
  transport retry was exercised once: the 产地市场通知 needed `2` retries
  and completed (the same document failed with a `Connection error` on the
  pre-retry v6 run, preserved as `official_policy_gpt56_luna.v6.no_retry.jsonl`).
  `document_extraction` completed `20/20`; `document_type` = 18 通知 / 1
  通报 / 1 意见; `doc_number`/funding null on all 20 (source HTML carries
  none); the 纲要印发通知 got 1 claim this run.
- **v6 vs v5 (same 20 docs).** Evidence mismatches `3 → 1`, invalid records
  `2 → 1`, failed records `0 → 0` (with retry). Addressee-style targets
  `5 → 4` by the deterministic rule; the model labels `15` claims `actor`
  itself. `strength_score` keeps the full band: `{2:4, 3:1, 4:15, 5:13,
  6:49, 7:85, 8:47, 9:16, 10:1}`. `review_hints` fire on `58` claims.
  Residual mismatch rate is ~0.4% and is stochastic (each run shows
  different violation patterns — punctuation, insertion skipping, or
  paraphrase); the exact-substring binder and `evidence_binding_review`
  lane are the designed safety net, so further prompt iteration is not
  planned.
- **Review queue v6.**
  `data/raw/policy/official/research_probe/official_policy_gpt56_luna.v6.review_queue.v1.jsonl`
  (v1 format unchanged, field-identical to v1): primary lanes
  `target_normalization_review=19`, `evidence_binding_review=1`;
  `signal_promotion_eligible=0`, `policy_signal_created=0`,
  `factor_proposal_created=0`, `production_allowed=0`, `research_only=true`.
- **Gate remains `pause_expansion`.** JSON `20/20` meets the gate criterion
  but the single evidence mismatch does not, so the gate is honestly
  recorded as not passed. No policy signal, factor proposal, daily factor,
  backtest, or fund-selection result was created; `production_allowed=false`
  remains in force. The probe only evaluates structured extraction and
  evidence binding, not full policy semantic correctness.
- **Human review checklist.** `docs/official_policy_v6_review_checklist.md`
  is the actionable review surface for the v6 queue: the 1
  `evidence_binding_review` claim with the exact verbatim fix, a spot-check
  table of the 17 strength 9-10 claims (all supported by direct funding or
  coercive constraint evidence) and 4 strength 0-2 claims (all pure
  direction), the 192 unique target objects for taxonomy work (with the
  recommendation to map policy objects to 申万 industries as a two-layer
  mapping, following the industry-dictionary + confidence-tier pattern from
  the GitHub research), and document-level notes (doc_number/funding nulls
  confirmed against source content; effective_to on 1 doc; 纲要印发通知 has
  a thin 1-claim extraction because the 纲要 body is an attachment).
- **Factor formula mining (research-only, 2026-08-09).**
  `scripts/mine_policy_factor_formulas.py` reads a probe manifest, matches
  claims against hand-picked policy themes, and emits `FactorProposal`
  records that pass `validate(for_submission=True)`; output goes to
  `data/raw/policy/official/research_probe/official_policy_gpt56_luna.v6.factor_proposals.v1.jsonl`.
  Three formulas mined from v6: `agri_machinery_subsidy` 农机报废更新补贴强度
  (`sum(strength_score)` = 82.0 over 10 claims, 1 doc, expected_direction=1),
  `feed_substitution` 养殖业节粮与饲料替代强度 (`mean(strength_score)` =
  6.87 over 15 claims, 2 docs, +1), `agri_input_supervision` 农资监管收紧强度
  (`mean(strength_score)` = 7.53 over 30 claims, 7 docs, -1). All three are
  `origin=llm_document`, `status=research_candidate`, bound to v6 claim_ids
  via `claim_refs`, inputs restricted to `REGISTERED_POLICY_CLAIM_FIELDS`.
  Hard boundary: none of the 231 v6 claims has a normalized target_id, so
  `claim_can_enter_fund_mapping` is false for all of them — these proposals
  are hypothesis material only, nothing was written to `policy_store`, no
  factor was registered, and no signal/backtest was created.

- **Factor research cards.** `docs/policy_factor_research_cards.md` turns
  the 3 mined proposals into research cards: formula definition, bound
  claims, expected mechanism, verification design, and the four common
  blockers before any of them can be registered (strength review ->
  target normalization -> corpus expansion -> return alignment). Registering
  a factor formally requires an IC result file read by
  `scripts/_register_factors.py`; the cards are the pre-IC research ledger,
  not registrations.

- **Target normalization dictionary v1 (research-only, 2026-08-09).**
  `data/raw/policy/official/research_probe/target_dictionary.v1.yaml` is the
  hand-curated two-layer lexicon (policy-object ontology -> 申万 industry /
  concept board) for the v6 probe targets. Six subsets: 农机 (机械设备/专用设备),
  饲料 (农林牧渔/饲料), 种业 (农林牧渔/种植业), 兽药 (医药生物/动物保健),
  水产 (农林牧渔/渔业), 粮食 (农林牧渔/种植业). Keywords are substring-matched
  against `target_raw` first (confidence=high) and `action`/`instrument`
  second (medium); compound targets may hit multiple subsets by design.
  `scripts/normalize_policy_targets.py` runs fully local (no API): it reads
  the v6 manifest, validates the dictionary schema (unique subset_ids,
  non-empty keywords, `sw_industry` within `_KNOWN_INDUSTRIES`), and emits
  per-claim records plus coverage stats to
  `official_policy_gpt56_luna.v6.target_normalization.v1.jsonl` / `.stats.json`.
  Coverage over v6: 230 observed claims, 15 actor claims excluded, 75 matched
  (69 high + 6 medium-only) = 34.9% of the 215 eligible; per-subset claim
  counts: agri_machinery 12, feed 15, seed 24, vet_drug 12, aquatic 15,
  grain 9 (87 with cross-subset hits). All 9 medium matches were manually
  reviewed as defensible (e.g. 饲草供应、粮食用量占比、精准饲料配方、粮油单产提升).
  Top unmatched targets (展会活动 6, 新型农业经营主体 5, 中央预算内投资农业
  建设项目 4, 渔政执法案卷 4, 家庭农场/农民合作社 4, 三品一标 3+3, 肥料/农资 3+2,
  肉牛/养殖场户 2+2) are the candidate list for subsets 7+ (农资、养殖、主体类、
  会展). Still research-only: no `policy_store` write, no factor registration,
  no signal/backtest; `production_allowed=false` unchanged. Tests added in
  `tests/test_target_normalization.py` (12 cases: schema validation, match
  tiers, cross-subset, actor/status filtering, stats, CLI round-trip).



- **Contract freeze & evolution policy (2026-08-09).**
  `docs/policy_contract_freeze.md` locks the anti-rerun design for the 3-5
  year corpus expansion. Four layers with explicit rerun costs: L0 采集
  (re-fetch, no API), L1 LLM extraction (PROMPT_VERSION/model/config change
  -> full API rerun, the only expensive layer), L2 post-processing (offline
  replay from stored `raw_model_output`/`parsed_model_output`, ~0 cost), L3
  derived artifacts (triage/normalization/proposals/stats, local, zero cost).
  Evolution rules: L1 additive-only (new optional fields; semantic changes
  require a rerun-cost proposal approved by the user), L2 changes go to
  derived views instead of rewriting the append-only manifest, new metadata
  goes into the claim `attributes` extension slot, L3 evolves freely.
  Verified replayability: all 20 v6 `raw_model_output` entries are valid JSON
  and equal to `parsed_model_output`; 231/231 claims are derivable from the
  parsed output. Expansion flow: append new candidates (new record_ids),
  never touch old manifests, merge only in L3.



- **Contract v7 locked after the field-value audit (research-only, 2026-08-09).**
  The first audit round over the v6 20-doc output found low-value fields:
  `explicitness` was 231/231 `explicit` (zero information), `scope` had no
  definition in the v6 prompt (drifted into purpose/action lists), and
  `quant_unit` was used as a dump for descriptive text (8 claims carried
  phrases like "3月启动，9月底前完成"). v7 (`official-policy-policy-claim-v7`)
  therefore: removed `explicitness`; defined `scope` = policy goal/expected
  effect (short verbatim phrase); tightened `quant_unit` to standard measure
  units (descriptive values are cleared by the post-processor); added
  `funding_source` (funding source, e.g. 超长期特别国债/中央预算内投资); and
  normalized `direction` to string labels only. Two 3-doc trials validated
  the change: trial1 3/3 JSON with 3 evidence mismatches (random
  concatenation, verified as stochastic), trial2 3/3 JSON with 0 mismatches
  and 0 validation errors - no prompt regression.
- **v7 full run (20 docs).**
  `data/raw/policy/official/research_probe/official_policy_gpt56_luna.v7.jsonl`:
  20/20 JSON success, 199 claims (198 observed + 1 ambiguous), 0 failed, 1
  evidence mismatch (parenthesis insertion truncated: `部畜牧兽医局）` instead of
  the full `（以下简称“部畜牧兽医局”）`), 1 empty-claim document (纲要印发通知,
  body is an attachment). Gate honestly stays `pause_expansion`. Field audit:
  `funding_source` non-null on 15 claims / 8 sources (超长期特别国债×2,
  中央预算内投资×6, 中央和省级财政资金, 地方财政, 地方优势特色农产品保险奖补资金,
  政府性融资担保, 金融机构, 中央和地方资金) - genuine new information not
  derivable from old fields; `scope` converged to short goal phrases; 41
  clean `quant_unit` values; `direction` all strings (positive 156 / negative
  20 / neutral 22 / mixed 1); `strength_score` full band with 3 claims at
  0-2. Claim count dropped 231 -> 199 due to model granularity randomness.
- **v7 derived lanes (research-only).**
  Review queue `official_policy_gpt56_luna.v7.review_queue.v1.jsonl`
  (empty_claim_set_review=1, evidence_binding_review=1,
  target_normalization_review=18; 0 promotions, production_allowed=0).
  Target normalization over v7: 198 observed, 25 actor, 62 matched, 35.8%
  coverage (dictionary v1 unchanged, stats
  `…v7.target_normalization.v1.stats.json`). Factor proposals re-mined to
  `official_policy_gpt56_luna.v7.factor_proposals.v1.jsonl` (same 3 themes;
  agri_machinery sum=77.0/10 claims/1 doc, feed_substitution mean=6.25/12
  claims/2 docs, agri_input_supervision mean=8.00/26 claims/7 docs; new
  proposal_ids). The mining script defaults now point at v7 (an earlier
  rerun accidentally overwrote the v6 proposals file; it was restored
  exactly by deterministic replay - all three v6 proposal_ids match the
  research cards). v6 manifest, review queue, proposals and normalization
  outputs remain on disk as the historical version.


- **v7 复核收尾（2026-08-10，agent 代复核）**：评审队列 20 条全部写回
  `review_annotations` 批注（原字段不变；仅 `49537fb1` 的 4 个字段按清单修复）。
  证据失配 1 条已修复：引文改为正文连续子串 `负责制定并组织实施3个计划`，恢复
  observed，队列口径「证据零失配」达成；v7.jsonl 原始输出保留 ambiguous 不变。
  强度分 19 条抽查全部与原文一致（16 条 9-10 分均有直接资金/强制约束原文、3 条
  0-2 分确无抓手）；空主张 1 篇确认为附件不在 HTML（通知壳 197 字）；
  `effective_to=2025-12-31` 核对原文「实施期限为2025年1月1日至12月31日」正确；
  `funding_source` 15 条中 8 条为真实资金支持、7 条（cd966a8c×6 + e44b48dd
  报送类 1 条）为项目名继承弱标注，建议因子计算不计为资金信号；scope 抽查 10 条
  为短目标短语；quant_unit 41 条全标准单位。target 归一化复核：62 条匹配全部
  正确（6 条 medium 为 action/instrument 词面命中，其中 fdf4b571 家庭农场弱
  命中建议低权重）；未匹配 114 条分类出 8 个词典扩展候选子集（展会活动/渔政执法/
  农资肥料/养殖-肉牛/新型农业经营主体/三品一标/农产品产地市场/中央预算内投资
  农业项目），执行结果/程序/材料类保持 temporary；词典 v1 未改（扩展属规则变更，
  需单独流程）。**门禁仍 `pause_expansion`**：人工修复不自动视为通过，是否放开
  由后续 gate 流程决定。复核详情见 `docs/official_policy_v7_review_checklist.md`
  第 9 节；队列备份 `_review_tmp_official_policy_v7_review_queue.bak_20260810.jsonl`。

- **Derived features layer v1 (research-only, 2026-08-09).**
  `scripts/extract_policy_derived_features.py` reads the v7 manifest + the
  snapshot manifest + the raw MOA HTML bodies and derives four conservative
  features per observed claim into
  `official_policy_gpt56_luna.v7.derived_features.v1.jsonl` (+ `.stats.json`):
  `policy_delta` (+1/-1/0/null: numeric 由X..Y comparison first, then
  positive/negative word rules, goal statements=0, else null; suspicious
  hits only enter `attributes.review_hints`), document
  `has_attachment`/`attachments` (附件: marker), `legal_basis`
  (根据/依据/按照《...》 in the first 600 chars), and `applicable_scope`
  (all/conditional/pilot/null). Real v7 output: 198/198 observed claims
  covered, 20 docs processed; delta +1=9, -1=0, 0=12, null=177;
  attachments 9/20 docs; legal basis 5/20 docs; scope all=12,
  conditional=3, pilot=2, null=181; 1 review hint (取消资格 is an
  enforcement outcome, guarded to null). Agent-led review (2026-08-09,
  digest `…derived_features.v1.review.md` in the probe lane) confirmed all
  9 `+1` and 12 `0` deltas against the original text and fixed one scope
  false positive: 所有 matched inside 车辆所有权人 (ownership), now guarded
  with `所有(?!权|人)`; final scope all=12. Deterministic rerun verified
  (byte-identical jsonl + stats), `production_allowed=false` untouched,
  nothing written to `policy_store` or factor lanes.
- **Derived features layer v2 (research-only, 2026-08-09).**
  `…derived_features.v2.jsonl` closes the two v1 conservative gaps with
  local rules only: chained legal-basis citations (顿号/逗号/和/及/以及
  joined 《…》 after 根据/依据/按照, e.g. all 7 遗传改良计划 from
  10b6c9c7) and stitched wrapped attachment titles (fc343cb7 item 3 →
  “_____省（自治区、直辖市）肥料质量监督抽查计划统计表”; issuer/date/
  embedded-content lines are never stitched). v1 files remain on disk.
  Re-audit against raw bodies: 0 errors; 107 tests pass; deterministic
  rerun verified; delta/scope/hints identical to v1. Generalization check
  (2026-08-09): 12 non-v7 MOA documents sampled uniformly by publish date
  from the candidate pool (excluding the 20 v7 docs) - attachment /
  legal-basis extraction asserted against manually verified expectations
  12/12 (6 docs with 10 attachment titles incl. 1 stitched continuation,
  3 docs with legal basis incl. the 5-law chain in 074c5f72, 6 docs clean);
  2 pure-function regression cases added, 109 tests pass. The check is
  hardened as scripts/verify_policy_derived_generalization.py (fixed 12-doc
  assertions + full-coverage stats over all 444 local snapshots, byte-stable
  report, exit code as verdict; report in the probe lane). Full 444-doc scan:
  0 missing snapshots, 0 extraction errors, attachments 82/444 (18.5%),
  legal basis 64/444 (14.4%); v7's 9/20 (45%) and 5/20 (25%) are above the
  full-pool average as expected (v7 is a policy-rich selection). Remaining
  gap: single-source pool (all 444 candidates are moa_policy); miit/gov_cn
  allow-list and harvest CLI exist but no candidates/snapshots are collected
  yet.
- **Derived features layer v3 (research-only, 2026-08-09).** Stratified audit
  (24 docs sampled across attachment/legal-basis hit layers, plus full-pool
  suspicious-pattern scans) found 3 legal-basis false positives: shorthand
  references like 按照《通知》/《导则》 (documents already named earlier in the
  body, not superior citations; c9c0e868, 9d72a815, eb4cd732). Fixed with a
  39-word generic-document-title guard in _extract_legal_basis; full-pool
  residual 0, 12-doc sample still 12/12, v7 stats unchanged (attachment side:
  0 defects incl. space-formatted attachment blocks and long standard-number
  titles). Outputs …derived_features.v3.jsonl (+ .stats.json); v1/v2 kept.
  113 tests pass.
- **Derived features layer v4 (research-only, 2026-08-09).** Two new full-pool
  automated checks (embed-back: every extracted title must exist in the raw
  body; reverse-miss: every 根据/依据/按照《X》 reference in the 600-char head
  must be extracted) plus a fresh 20-doc random sample (seed 20260810) found
  2 real defects, both fixed in v4: (1) 95048042 - whitespace (newline +
  full-width indent) between 依据 and 《 silently dropped the whole citation
  chain; trigger now skips whitespace and blank-separated chains continue
  only when the next non-blank char is 《. (2) 89683297 - a whole-line
  parenthetical suffix （试行） after an *unnumbered* attachment title was not
  stitched; now stitched via conservative whitelist (试行/暂行/征求意见稿/
  送审稿/草案/year ranges; section headings like （一） never). v4 full pool:
  0 orphans, 0 reverse misses, 0 errors; legal basis 64/444 (111 items);
  12-doc sample 12/12; v7 stats unchanged; 118 tests pass. Outputs
  …derived_features.v4.jsonl; v1/v2/v3 kept.
  Round-3 random sample (seed 20260811, 25 docs): 0 new defects; 4 newly
  verified doc shapes (兽药通报 wrapped numbered attachments, 案例通报,
  名单通知, 一览表印发) added to the fixed assertion set (12->16 docs);
  the verification script now reports 16/16 plus full-pool checks.
- **Cross-source gap closed (v5, 2026-08-09).** Collected 24 gov.cn 国务院
  policy documents (2024-01..2025-08 uniform sample from ZUIXINZHENGCE.json,
  appended to the candidate manifest; 468 total). Found and fixed a real
  parser defect: gov.cn templates embed </html> mid-body, so
  handle_endtag's del stack[index:] dropped the whole stack and the document
  body was discarded (body_text = 19 chars). Fix: document-level closers
  (</html>/</head>/</body>) are ignored while deeper elements are still open.
  MOA parsing is byte-identical (v7 v4 jsonl hash unchanged). All 24 gov.cn
  docs verified against source (8 hits all correct); full-pool 468 docs:
  0 orphans / 0 reverse misses / 0 errors; fixed assertion set 16->24
  (24/24). miit list pages are JS-rendered with no server-side pagination
  (browser harvest needed); recorded as the next optional acquisition.
- **Round 5 (2026-08-09): 0 defects.** Sampling upgraded to draw from the
  unverified-but-hit pool (88 docs) instead of the full pool - every sampled
  doc carries false-positive risk to check. 30 docs verified against source:
  30/30 correct (full-width-colon 附件:, parenthetical-template titles,
  和/及 joined citation chains, bracket-shorthand chain breaks). Cumulative
  135 docs manually verified; 3 consecutive fresh-sample rounds with 0
  defects. Loop conclusion: rule coverage has converged; the standing
  defense is full-pool automated checks + the 24-doc fixed assertion set on
  every rule change.
- **Round 6 (2026-08-09): 1 defect found & fixed (v6).** Sampled 30 of the
  58 remaining unverified-but-hit docs (seed 20260813). Found one real
  defect: 29d3dece's single unnumbered attachment title wrapped mid-word
  (实施情⏎况汇总表) and was truncated at the line break. v6 now stitches an
  unnumbered title continuation only when the first line is incomplete (no
  strong title-ending suffix) and the next line ends with a title-completing
  suffix, stopping at dates / 附件 headers / numbered items / issuer lines;
  complete first lines never absorb annotation lines (（排名不分先后）) or a
  second unnumbered attachment. Re-verified 30/30 against source, full-pool
  468 docs 0 orphans / 0 reverse-misses / 0 errors, 24/24 fixed assertions,
  124 tests pass. Derived artifacts bumped to derived-features-v5 (v7 doc
  feature content byte-identical to v4 apart from version/record_id fields).
  Cumulative 165 docs manually verified; 28 unverified-hit docs remain for
  the next round.
- **Standard workflow codified (2026-08-09):** L3 rule evolution now follows the
  locked random-verification loop in docs/policy_contract_freeze.md §7 - build
  the unverified-but-hit pool, fixed-seed sample (30/round), verify each doc
  against source text, fix defects with the mandated regression matrix
  (24-doc assertions, full-pool embed + reverse-miss checks, tests, version
  bump, byte-determinism rerun), record the round, repeat until convergence
  (3 consecutive clean rounds and pool <= 1 round); re-escalate on corpus
  expansion or structural changes. Rule 6 of the locked evolution rules makes
  the loop mandatory for any derived-layer rule change.
- **Round 7 (2026-08-09): 28/28 correct, 0 defects; pool exhausted.**
  Sampled the remaining 28 unverified-but-hit docs (seed renamed to `round-7`
  - date-like seeds 20260810..20260814 were round indices, not run dates, and
  the convention is now date-decoupled per freeze 7.1). All verified against
  source (6-item numbered attachment lists, mid-word wrap stitching via v6,
  standard-name citations like C 0401-2024, contract-consistent conservative
  misses for trigger-then-noun-phrase citations). Cumulative 193 docs manually
  verified; the hit pool is now empty, so the random-verification loop pauses
  per 7.3 until corpus expansion or structural changes. No rule change, so
  derived-features-v5 artifacts unchanged.
- **Round 8 (2026-08-09): empty-pool verification, 30/30 correct, 0 defects.**
  After the hit pool was exhausted, the loop extended per 7.1 to the
  no-hit pool (319 never-verified docs with empty extraction) to check the
  false-negative side: 30 sampled (seed `round-8`) all confirmed truly empty
  (26 Q&A reply abstracts + 2 印发通知 deep checks incl. 6915b749 where the
  trigger is followed by prose, not 《). Cumulative 223 docs verified; 289
  no-hit docs remain. No rule change; derived-features-v5 artifacts unchanged.
- **Round 9 (2026-08-09): empty-pool verification, 30/30 correct, 0 defects.**
  30 more no-hit docs sampled (seed `round-9`): 22 Q&A replies + 8 notices/
  guidance deep checks (绿剑护粮安 action notice, 七部门印发 notice,
  稻渔综合种养, 检查站管理指引, 重点实验室管理规定, 休渔执法行动, etc.) -
  no attachment markers, head triggers all non-《 forms; 《…》 after 印发 is
  correctly not a citation. Cumulative 253 docs verified; 259 no-hit docs
  remain. No rule change.
- **Round 10 (2026-08-09): empty-pool verification, 30/30 correct, 0 defects.**
  30 more no-hit docs sampled (seed `round-10`): 27 Q&A replies + 3 notices
  deep checks (高素质农民培育 / 休渔后期监管 / 远洋渔业纾困) - all truly
  empty; boundary case confirmed: 按照+机关印发的《…》 stays a conservative
  miss per contract (same family as 6350959f/269ec3b2). Cumulative 283 docs
  verified; 229 no-hit docs remain. No rule change.
- **Round 11 (2026-08-09): empty-pool verification, 30/30 correct, 0 defects.**
  30 more no-hit docs sampled (seed `round-11`): 24 Q&A replies + 6 notices/
  opinions deep checks (订单农业名单公布, 休渔专项执法, 品种全链条管理措施,
  落实中央文件通知 - 《》 in title but no trigger+《 in head, 农业科普意见,
  新型经营主体行动方案) - all truly empty. Cumulative 313 docs verified; 199
  no-hit docs remain. No rule change.
- **Round 12 (2026-08-09): empty-pool verification, 30/30 correct, 0 defects.**
  30 more no-hit docs sampled (seed `round-12`): 23 Q&A replies + 7 notices/
  opinions/methods deep checks (种业监管执法年方案印发, 养殖业节粮行动意见 -
  same topic as v7 doc ec530ea2, 三部门食物营养纲要印发, 金融支农典型案例,
  丰收奖办法修订印发, 农业重大自然灾害应急预案印发) - all truly empty.
  Cumulative 343 docs verified; 169 no-hit docs remain. No rule change.
- **Round 13 (2026-08-09): empty-pool verification, 30/30 correct, 0 defects.**
  Pool rebuilt on a transparent, reproducible rule because the exact
  319-doc pool prefixes of rounds 8-12 were never persisted: moa no-hit
  331 minus 36 verifiable verified docs = 295. Seed `round-13` sample:
  all 30 are 2024-2026 Q&A reply abstracts - no attachment markers, no
  trigger+《 in head (《》 citations all follow non-triggers like 印发/
  制定/贯彻). Plus 3 supplementary deep checks of pool notices/opinions
  (a1097eb7 农机购置补贴印发通知, 5703265f 智慧农业行动计划印发通知,
  bc8fd3a4 绿色转型指导意见) - all truly empty. Cumulative 373 docs
  verified; 265 no-hit docs remain under the rebuilt accounting. No rule
  change; derived-features-v5 artifacts unchanged.
- **Round 14 (2026-08-09): empty-pool verification, 30/30 correct, 0 defects.**
  30 more no-hit docs sampled (seed `round-14`) from the rebuilt pool
  (295 - 30 = 265): 28 Q&A replies + 2 notice deep checks (5d337b26 七部门
  稳定肉牛奶牛生产通知 with inline requirements, fdf4b571 典型案例征集通知)
  - all truly empty; body lengths 444-2941 rule out parse-failure false
  negatives. Cumulative 403 docs verified; 235 no-hit docs remain. No rule
  change; derived-features-v5 artifacts unchanged.
- **Round 15 (2026-08-09): empty-pool verification, 30/30 correct, 0 defects.**
  30 more no-hit docs sampled (seed `round-15`) from the rebuilt pool
  (235): 27 Q&A replies + 3 notice deep checks (a70b3711 牛冷冻精液监管,
  797f4ff4 海洋牧场规范印发 96-char notice shell, e456abaf 三部门生猪保险)
  - all truly empty; short replies (3e0f0aac 354, dab89f79 331) are intact
  originals, not parse failures. Known pool residue: d89ff677/e369fee5 were
  already checked in round 12 - re-verification matches; added to round-16
  exclusion. Cumulative 433 docs verified; 205 no-hit docs remain. No rule
  change; derived-features-v5 artifacts unchanged.
- **Round 16 (2026-08-09): empty-pool verification, 30/30 correct, 0 defects.**
  30 more no-hit docs sampled (seed `round-16`) from the rebuilt pool
  (204 after adding round-12 residue 1ddba87f): 23 Q&A replies + 7 notice/
  bulletin deep checks (41de4852 稳定肉牛生产, 846fc7f6 电子证照标准印发
  288-char shell - 《…产地检疫合格证》(C 0375-2024) after 制定了, 71994d86
  休渔典型案例通报 inline cases, 7ad25fcc 种业方案印发 inline, b4972774
  公共服务案例征集, 9b18418d 渔政亮剑2024 cases inline, 41823eb9 强制免疫
  意见印发) - all truly empty. 41de4852 is a v7 doc (claim-level reviewed
  in v1 audit) now doc-level verified for the first time. Cumulative 463
  docs verified; 174 no-hit docs remain. No rule change.
- **Round 17 (2026-08-10): empty-pool verification, 30/30 correct, 0 defects.**
  30 more no-hit docs sampled (seed `round-17`) from the rebuilt pool
  (174): 25 Q&A replies + 5 notice/opinion deep checks (a1097eb7 农机补贴
  印发 254-char shell - round-13 supplementary repeat, consistent; c3801d16
  科技创新重点领域印发 194-char shell with separate attachment snapshot;
  cda3cb95 农机中试验证意见, cb83c0e4 精准用药行动, be7a1893 禁限用农药
  整治) - all truly empty. Boundary confirmed: 25890372 按照 then a full
  clause then 《 (制定并发布) - the citation is not chained to the trigger,
  correctly not extracted. Round-13 supplementary checks (a1097eb7/5703265f/
  bc8fd3a4) added to round-18 exclusion. Cumulative 493 docs verified; 144
  no-hit docs remain. No rule change.
- **今日收工（2026-08-10）**：派生层随机核验循环今日完成第 13–17 轮（5 轮 × 30 = 150 篇，全部 0 缺陷、无规则变更，产物保持 `derived-features-v5`）；
  累计人工核验 493 篇（有提取池 193 + 无提取池 300）。池记账已固化：全量样本清单持久化到 `research_probe/derived_verification_rounds.v1.jsonl`
  （第 13–17 轮已回填），契约 7.1 已加"全量样本必须持久化"强制项（第 8–12 轮因只记重点文档导致池组成不可还原）；
  重建口径无提取池剩 144 篇，下次开工从第 18 轮继续（种子 `round-18`）；池核验完毕后按契约 7.3 暂停循环，待扩语料（如 miit 浏览器采集）重新升频。
- **第 18 轮（2026-08-10）**：无提取池再抽 30 篇空结果确认属实 **30/30、0 新缺陷**（26 篇答复/提案 + 4 篇通知/意见深查：f0dffc3b 大地流彩印发通知（根据…部署和《指引》契约边界正确不提取）、cd966a8c 竣工验收办法印发壳 410 字、ef045ef2 智慧农业指导意见 5110 字、24977fe6 海洋渔业资源调查评估通知；含 10 篇第 8–12 轮重复样本结论一致）；累计人工核验 523 篇，无提取池剩 114 篇（其中 5703265f/bc8fd3a4 为补充深查已核验、仅排除不抽样）。无规则变更，产物保持 derived-features-v5。
- **第 19 轮（2026-08-10）**：无提取池再抽 30 篇空结果确认属实 **30/30、0 新缺陷**（27 篇答复/提案 + 3 篇通知深查：11882b25 动物检疫监督专项行动通知、e44b48dd 报废更新补贴四部门通知、a162740a 现代农事综合服务中心六部门通知；eb4cd732 按照《导则》简称守卫确认正确不提取；含 14 篇第 8–12 轮重复样本结论一致）；累计人工核验 553 篇，无提取池剩 84 篇（其中 5703265f/bc8fd3a4 仍为补充深查排除）。无规则变更，产物保持 derived-features-v5。
- **第 20 轮（2026-08-10）**：无提取池再抽 30 篇空结果确认属实 **30/30、0 新缺陷**（26 篇答复/提案 + 4 篇通知/意见深查：960a58b9 五部门典型案例征集通知、743f4043 高素质农民培育通知、e8ab4405 央行+农业农村部金融服务乡村全面振兴意见、59cd8a2e 打击非法捕捞涉渔船舶港口国检查意见；含 7 篇第 8–12 轮 + 1 篇第 2/3 轮重复样本结论一致）；累计人工核验 583 篇，无提取池剩 54 篇（其中 5703265f/bc8fd3a4 仍为补充深查排除）。无规则变更，产物保持 derived-features-v5。
- **第 21 轮（2026-08-10）**：无提取池再抽 30 篇空结果确认属实 **30/30、0 新缺陷**（30 篇全为答复/提案答复，正文完整；含 19 篇第 8–12 轮重复样本结论一致）；累计人工核验 613 篇，无提取池剩 24 篇（其中 2 篇补充深查排除）。无规则变更，产物保持 derived-features-v5。
- **第 22 轮（2026-08-10，收官）**：无提取池剩余 22 篇全量核验 **22/22、0 新缺陷**（19 篇答复/提案 + 3 篇通知深查：c35d2b25 执业兽医继续教育通知、80d24ebf 六部门农资打假通知、e4f61579 渔政亮剑2025典型案例通知；含 10 篇第 8–12 轮重复样本结论一致）；累计人工核验 635 篇（有提取池 193 + 无提取池 442），无提取池清零（仅剩 5703265f/bc8fd3a4 补充深查已核验、保留计数）。**循环按契约 7.3 暂停**，待扩语料（新来源/新部委/新模板，如 miit 浏览器采集）重新升频。无规则变更，产物保持 derived-features-v5。


### Policy raw-material TODO (canonical, 2026-08-08)

- **P0 complete:** preserve today's official snapshots and manifests; verify
  JSONL parsing, raw-file existence, SHA-256 equality, HTTPS host boundaries,
  date range, ID uniqueness, and idempotent rerun behavior. The focused
  source/batch suite passed `9` tests and the three acquisition modules
  compiled successfully.
- **P0 complete:** the fixed 20-document GLM probe (v2, GLM-4-9B) and its
  deterministic, idempotent research-only review queue are retained. The v2
  queue is the next review surface; it is not a promotion or signal input.
- **P1 (paused, 2026-08-10):** derived-features 随机核验循环——无提取池已于第 22 轮核验完毕（累计人工核验 635 篇），按契约 7.3 暂停；待扩语料（新来源/新部委/新模板，如 miit 浏览器采集）后重新升频，届时从种子 `round-23` 起继续。
- **P1 next (2026-08-10):** 已核验排除集持续维护：第 13 轮补充深查（a1097eb7/5703265f/bc8fd3a4）与第 12 轮抽查命名（1ddba87f/d89ff677/e369fee5）已并入，
  后续建池一律以"注册表 + 排除集"重建，杜绝重复样本。
- **Superseded note (2026-08-10):** 以下三条 GLM-4-9B 探针阶段 P1 项（Z1 重跑、v2 证据绑定复核、v2 target 归一化）已被 v7 契约（gpt56-luna）与派生层工作取代，
  仅保留追溯；若用户明确要求恢复 GLM 探针路径再重新启用。
- **P1 next:** rerun the fixed 20-document probe with
  `THUDM/GLM-Z1-9B-0414` and its fixed parameters (`temperature=0.6`,
  `top_p=0.95`, no `top_k`) only when an explicit rerun is authorized and a
  SiliconFlow API key is available. Record the failure or successful
  replacement attempt; do not silently switch to MiMo, Ollama, Qwen,
  DeepSeek, or another model.
- **P1 next:** manually review the v2 evidence-binding records and all `13`
  unmatched evidence spans. Keep a claim `observed` only when every
  evidence span is an exact substring of the normalized original body.
- **P1 next:** review the two claim-contract records, then normalize the
  target taxonomy for all `69` candidate claims. Unknown targets retain
  `target_raw` and remain `temporary` or `ambiguous`; no fund/industry mapping
  is inferred.
- **P1 next:** obtain or document historical availability evidence separately
  from the current snapshot retrieval time. Until then, retain the actual
  `retrieved_at` as `available_at` and preserve any
  `published_at_fallback` effective-date marker.
- **P2 later:** after the `18/20` JSON gate and evidence-binding review pass,
  perform human semantic review and design policy-signal/factor candidates
  under a separate research-only manifest. A stronger SiliconFlow Qwen or
  DeepSeek comparison requires explicit user authorization; it is not an
  automatic recovery path.
- **Deferred:** signal promotion, formal factor integration, daily factor
  writes, historical recomputation, backtests, and fund selection remain
  closed until target normalization, timing/evidence review, and independent
  out-of-sample validation are complete.

### Walk-forward and backtest boundary (2026-08-07)

- Walk-forward is the research/validation protocol: fit or select a model only
  on a past training window, freeze its factors/weights/thresholds, evaluate
  the next out-of-sample window, then roll the window forward.
- The `core/backtest/` framework is execution and data infrastructure: NAV
  loading and contracts, chronology checks, positions/cash, costs, metrics,
  reports, and deterministic artifacts. It can run a fixed strategy without
  fitting a model.
- `scripts/factor_walkforward.py` is a factor-selection/portfolio research
  runner with its own walk-forward portfolio simulation. It must not be used
  alone as proof that the daily T execution semantics are correct.
- `scripts/research_factor_t_bridge.py` is the current T-specific research
  bridge: it performs rolling train/test factor fitting and sends the frozen
  out-of-sample `factor_t_scores` plus the original T intent to
  `core.trading.engine.run_t_trading`, which owns daily signal and next-real-
  NAV execution semantics.
- The current scope has one T strategy only. The no-factor baseline and the
  factor-filter version are two controlled variants of the same original T
  intent, not two independent T strategies.
- Evidence must remain separated: walk-forward measures model generalization;
  the backtest/T executor measures trading behavior under the execution
  contract. A result from one path must not be reported as validation of the
  other. The combined bridge remains research-only with Gate and production
  protections closed.

### Factor-T next queue (2026-08-07)

- **P0 completed:** the bounded 5-fund, one-fold QDII/T diagnostic now has
  reproducible no-factor and factor-filter variants, a 252-observation-day
  test window, zero/base/stress costs, factor coverage, rejection reasons,
  exposure/turnover/cash diagnostics, and blocked risk-exit counts. The latest
  high-IC artifact is recorded in the checkpoint below.
- **P0 completed (2026-08-08):** the same high-IC rule was run across 18
  rolling out-of-sample folds on the fixed 5-fund QDII cohort, with 1 separate
  final holdout. The rule selects the top 3 factors by absolute mean training
  IC, breaks ties by absolute ICIR, and uses signed mean-IC weights; no
  holdout/test-period selection or parameter promotion was performed.
- **P1 risk-exit sensitivity:** keep the current default decision that the
  factor may reject risk exits, but add a research-only comparison in which
  stop-loss/take-profit exits bypass the factor. Decide whether this risk
  policy is acceptable from drawdown and tail-loss evidence, not from return
  alone.
- **P1 model robustness:** across out-of-sample folds, inspect selected-factor
  overlap, signed IC direction, score distribution concentration, coverage,
  effective trade count, turnover, Sharpe, Calmar, and maximum drawdown. Do
  not select a threshold from one highest-return row or from test-period data.
- **P2 performance:** only after the bounded diagnostic is clean, optimize the
  run-scoped visible-factor snapshot cache or vectorized computation. Any
  cache must retain the strict pre-signal NAV boundary and must not promote
  `chronology_status=not_established` persisted panels into historical use.
- **Deferred factor sources:** static, JSON, tsfresh, mined, and other factor
  panels remain outside historical T filtering until explicit valuation,
  publication, availability, and computation chronology is established.
- **Completion evidence:** the next factor-T round is complete only when the
  bounded artifact is reproducible, baseline/filter metrics and rejected risk
  exits are present, all boundary flags remain `research_only=true`,
  `gate_unlock=false`, and `production_allowed=false`, and no parameter is
  promoted as optimal without out-of-sample support.

### Factor-T bounded diagnostic checkpoint (2026-08-07, latest)

- **Confirmed selection change:** the previous random run sampled 3 factors
  from a 15-factor NAV pool and assigned random direction-aware weights. The
  latest run uses all 30 NAV factors, computes date-wise cross-sectional
  Spearman IC only from the training interval, selects the top 3 by absolute
  mean IC (absolute ICIR breaks ties), and normalizes signed mean-IC weights.
  Training transforms and the factor-T score distribution remain frozen before
  the test interval.
- **Latest high-IC model:** `max_dd_duration` (mean IC `-0.2354`),
  `vol_adj_mom` (`-0.2107`), and `hurst` (`-0.2034`), trained on
  `2024-04-30` through `2025-05-30`. The test interval is
  `2025-06-03` through `2026-06-25` (`252` common NAV observations) across
  the same 5 QDII funds; factor coverage is `1260/1260`.
- **Base-cost result, exploratory only:** with `base_buy_amount=1000` and
  20 bps costs, the per-fund mean no-factor T return was `-0.4111%` and the
  high-IC filtered T return was `+0.4925%`, a `+0.9036` percentage-point
  difference. This is not a capital-weighted portfolio result and is not
  evidence of alpha: the filter rejected `221/252` factor-filter events,
  reduced mean exposure by about `3.16` percentage points, and blocked `23`
  risk exits in this fold.
- **Artifacts:**
  `D:\tmp\random_qdii_factor_t_20260807_1y_high_ic_buy1000.json` is the
  latest high-IC result; the random one-year control remains at
  `D:\tmp\random_qdii_factor_t_20260807_1y_buy1000.json`.
- **Verification:** the focused factor/T and bridge boundary passed `34`
  tests, both changed research scripts compiled, and the artifact retained
  `research_only=true`, `gate_unlock=false`, and `production_allowed=false`.
- **Pending interpretation:** risk-exit bypass, exposure-matched hold/cash
  controls, and a larger active-trade cohort remain open. Do not promote the
  high-IC result or its factor set as optimal.

### Factor-T rolling walk-forward checkpoint (2026-08-08)

- The fixed 5-fund cohort produced `1792` common NAV observations, `18` OOS
  folds, and exactly `1` final holdout. The holdout begins at `2024-12-10`, is
  excluded from OOS summaries, and has its own comparison summary.
- The reproducible artifact is under
  `D:\tmp\qdii_factor_t_walkforward_20260808_high_ic_buy1000`; the result hash
  is `c411d951ab6b679ae7155fd17577352d7154bde649d5318117d4487f857ce451`, and
  the manifest hash is
  `91764bb3c5676d94fd62b3a0a35b837bcff2a76c24f5de591a9629415f93d86f`.
- At base cost, the factor filter's mean per-fund/per-fold OOS return was
  `0.0068%` versus `0.0991%` for the no-factor baseline; mean delta was
  `-0.0922` percentage points and the positive-delta ratio was `30%`. OOS
  factor-score coverage was `100%`. The final holdout is descriptive only:
  its mean delta was `+2.2591` percentage points across 5 fund rows, with
  `47.8` blocked risk exits per fund on average; it must not override the OOS
  result.
- All `8550` execution comparison rows had non-empty day results after the
  NAV contract fix. The artifact retains `research_only=true`,
  `gate_unlock=false`, and `production_allowed=false`; no factor set is
  considered optimal.

### Backtest framework health checkpoint (2026-08-07)

- The five issues found in the framework health check are fixed: absolute
  position exposure now preserves residual cash, signal caching is bound to
  `(date_range, min_confidence)`, `select_universe`/`select_qdii` pass the
  requested `min_nav_days`, reports label signal and return months explicitly,
  and incomplete benchmark series render as `N/A` without aggregate excess
  statistics.
- Regression coverage is in
  `tests/test_backtest_framework_fix.py`. The final focused backtest suite
  passed `84` tests; the extended backtest/report suite passed `161` tests,
  and the affected report/artifact subset passed `18` tests after the final
  label-only report adjustment.
- `py_compile` and `git diff --check` passed. Three existing pandas warnings
  remain as low-priority hygiene: two intentional malformed-date parsing
  warnings and one test-fixture warning caused by assigning timezone-aware
  data into a timezone-naive column. They do not change the fail-closed test
  results.

#### Historical-data carrying audit (2026-08-07)

- The historical path is now recorded explicitly as:
  `funds_universe.csv` → `BacktestData.load_all_nav(min_days)` →
  `load_nav_csv_with_metadata` / NAV validation / column selection / real-NAV
  contract → `nav_cache` → selection and scoring → monthly engine → report.
  Holdings, signals, factor snapshots, and the market benchmark are loaded as
  separate inputs; historical holdings and factor inputs remain as-of
  fail-closed paths.
- Fixed two data-carrying bugs: a cached short NAV series is reloaded when a
  later request raises `min_days`, and the default CSI 300 loader recognizes
  the repository's `data/historical/benchmark_csi300.csv` `close` column (as
  well as compatible `nav`/`unit_nav` columns). The latter prevents a missing
  benchmark from silently becoming an all-risk-on regime input.
- This audit's focused regression boundary passed **106 tests**. `py_compile`
  and `git diff --check` passed; the same three existing pandas warnings remain
  and are non-blocking.
- The path is still research-only: current NAVs are
  `unit_nav_unadjusted_research_only`, not a production total-return series;
  missing/stale period endpoints are not forward-filled, and Gate/production
  permissions remain closed.

### Milestone classification (2026-08-06)

- This round is a **major workflow breakthrough for the personal research
  lane**: the fixed 50-fund AKShare input moved from a summary-only audit to a
  hash-verified, replayable snapshot, a `READY_FOR_RESEARCH 50/50` cohort, a
  complete fixed bridge replay, and an independently hash-verified strategy
  difference report.
- It is **not** a major official-evidence or investment breakthrough. AKShare
  remains an unverified aggregator; official identity, publication/as-of,
  coverage, license, source approval, and production credibility remain
  unresolved. `official_evidence_readiness=0/50` and all Gate/production
  protections remain closed.
- The observed strategy differences establish reproducible calculation
  differences under the frozen unit-NAV input. They do not establish alpha,
  causal performance, superiority, or permission to trade.

### Closed; do not reopen without a new user request

- The fixed 50-fund strategy comparison is complete as a research-only
  artifact (`50/50`, status `RESEARCH_DIFFERENCE_OBSERVED`). The latest
  rerun from the AKShare snapshot below has report hash
  `a1fb11c6faa2cb5c6d6f6071d181de1b144c73f6240b82c98800dfa8c8849d3e`.
  Its strategy differences are observed, but its returns remain personal
  research diagnostics and are not production data.
- The NAV-factor optimization is implemented and verified. The fixed replay
  result hash is unchanged and the post-change median is about `2.7%` faster.
  Do not make another performance change merely to continue searching for a
  speedup.
- The official-evidence assembler's mixed-charset repair is implemented and
  verified. It now collects all explicit body `charset` declarations, chooses
  the uniquely best declared decode by replacement-character count, and
  fails closed when declarations tie. Round42 reassembly recovered five
  target-local identity/field results without changing any raw body or
  admission threshold. This is now historical maintenance, not an active
  research objective.

### Active queue, in order

1. **P0 — rolling high-IC T validation.** Reuse the same no-factor/factor
   control structure across multiple rolling train/test folds and an untouched
   final holdout; report factor overlap, signed IC stability, effective trades,
   turnover, drawdown, and exposure-matched returns.
2. **P1 — risk-exit policy comparison.** Run a research-only branch where
   stop-loss/take-profit exits bypass the factor, then compare tail loss and
   maximum drawdown against the current factor-blocking policy.
3. **P1 — control and cohort expansion.** Add explicit cash, buy-and-hold,
   no-factor T, and factor-filter T curves, then expand beyond the current 2–4
   active-trade funds without changing the frozen NAV contract.
4. **P2 — performance only after validation.** Optimize the visible-factor
   snapshot/cache path only after the multi-fold diagnostic is clean.
5. **Standing handoff boundary.** If a new research request arrives, reuse
   the immutable round under `D:\tmp\akshare_research_only_20260806_round1`
   for the fixed personal-research cohort, or reuse
   `D:\tmp\qdii_all_20260807_earliest_captured_v2` for the latest expanded
   QDII inventory. The prior `D:\tmp\qdii_all_20260806_final_plus_akshare_20260806`
   output remains historical evidence under the superseded contract. Create a
   new explicitly named round for new inputs. Keep `unit_nav` only, preserve
   provenance, and do not copy any temporary artifact into `data/**` or
   `results/**`.
6. **P2 — optional warning cleanup, only on explicit request.** If desired,
   make date parsing format-explicit in the two production paths and construct
   the mixed-timezone test fixture as `object` dtype. Re-run the focused tests
   and verify that this remains a warning-only cleanup with no NAV or timing
   semantic change. Do not broaden this into a data refresh or backtest run.

### Standing state

`research_only=true`, `BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
`optimization_allowed=false`, `shadow_allowed=false`, and
`production_allowed=false` remain in force. Independent orchestrator
acceptance has not been assigned.

### 测试方法论约束（2026-08-16，canonical；用户明确要求；2026-08-16 晚审查后补充）

- **所有回测/因子检验必须做样本内（IS）与样本外（OOS）分离**：参数选择（因子、TopK、频率等）
  只允许使用 IS 数据（行业轮动研究当前约定 IS=2023-04-04~2024-06，OOS=2024-07 起；数据起点以
  rev60 等需预热因子的全行业首个有值日为准），OOS 固定参数评估；禁止全样本选参后在同一样本上宣称结果。
- 全样本选参的 OOS 乐观偏差实测（2026-08-16 行业基金池选基，v2 口径）：泄漏选参 OOS 年化 65.6% vs
  IS 选参最优 29.0%，差异约 +37pp（v1 口径 +27pp）——必须避免。
- **同一调仓日历连续运行、按窗口切片评估**：IS/OOS 等子样本必须来自同一条连续回测序列（同一
  rebalance_dates 起点），禁止为 OOS 独立生成起始日期（2W 频率下独立日历与连续日历 64 调仓仅重合 47，
  累计收益差可达 15pp；M 频率不受影响）。
- **回撤必须用真实净值口径**：max_dd = max(cummax(cumprod(1+r)) - cumprod(1+r))，禁止算术累加近似
  （近似值系统性低估，实测 rev60_k7_M OOS 报告 14.8% vs 真实 22.0%）。
- 因子归一化只用截至 t 的数据（滚动/扩展分位），禁止全样本分位归一化（对组合类因子有分布泄漏，
  实测 Top5 选择重合率仅 52%；全期选基回测 f7 年化 15.7% -> 8.2%、虚高 7.5pp/年且早期最严重；
  已统一修复 is_oos / selection_bt / t1_open_bt）。
- 新挖掘的因子候选集应在 IS 内生成/筛选，OOS 只做验证，不得回头调整。
- **IC 弱 ≠ 轮动无 alpha**：横截面/时序线性 IC 与 TopK 轮动收益不同构（极端尾部选择）。
  对候选因子应做"筛选器/排序器分解"（TopK 未来收益 vs 因子覆盖子集 vs 池基准），
  并检查参数敏感性（2026-08-16 f1 实测：cs_IC OOS 仅 +0.010，但 8/8 配置 OOS 年化 34%~66%，
  alpha 来自排序器且只在 OOS 期生效）。
- **"候选可用"必须过两道门槛**（2026-08-16 f1 实测）：
  1) 费用敏感性：按实际换仓率计费（含申赎费）后超额仍为正且显著（f1 月频悲观档 +12~31pp，
     双周悲观档转负——频率选择本身是可用性的一部分）；
  2) 事前选参：滚动 IS walk-forward（每期用截至 r 的窗口回测选因子/参数）应能事前选中该因子
     （f1 滞后约半年：2024H2 选不出、2025 起自动切换；walk-forward OOS 30%~41% vs 事后最优 66%）。
  未过这两道门槛的因子只能算"候选"，不得宣称可用。
- **实盘候选必须建信号台账（paper tracking）**：每期记录信号日/生效日/因子/参数/选中标的，
  严格无未来函数（信号只用 <= 信号日数据；样本末外信号标 pending 且不计收益）；
  数据更新后重跑脚本推进台账（2026-08-16 起 f1 月频台账：results/research/paper_track_f1.json）。

## QDII Earliest-Captured History Contract Checkpoint (2026-08-07, latest)

- The QDII temporary research lane no longer requires a hard five-year or
  1,260-observation lookback. A target is mechanically stageable from the
  earliest record actually returned by the source when it has at least one
  finite positive `unit_nav`, verified response/body hashes, matching
  `fS_code`, unique strictly increasing dates, and no date gap above 45 days.
  `acc_nav` is not merged into the unit-NAV file; dates are not filled and
  predecessor/share-class histories are not joined.
- The offline re-consolidation reused the 12 immutable fetch directories
  (`b00`–`b10` plus `new_round`) under a new output root:
  `D:\tmp\qdii_all_20260807_earliest_captured_v2`. It covered all `534`
  explicit QDII candidates: `518` were staged and `16` were rejected. The
  candidate inventory hash is
  `4332417ce3af0d1eb7fbcbd848b21af3922d337bcc3281416503fdc8ed259909`, the
  staging hash is
  `0f73de014fe73f60a6c9e49061acfec23a626bd1e1063bc593fc5933b7797e24`, and
  the final summary hash is
  `7717fb9f2a2639d875e717a07fbe6c1fc15ba7ac5799cb255ee7533ced565fa7`.
- The `16` rejections are explicit and bounded: `3` transport/body-hash
  failures, `11` targets without an explicit usable `unit_nav` interface,
  and `2` targets whose observed maximum date gap exceeded 45 days. The
  short-history records are no longer rejected merely because they are short;
  `028491` is staged with its six source-captured observations from
  `2026-07-28` through `2026-08-04`. This is earliest-captured availability,
  not proof of complete fund-lifecycle coverage.
- The mechanical cohort is `READY_FOR_RESEARCH 50/50`, with `eligible_count=518`,
  `minimum_history_years=0.0`, `minimum_observations=1`, and
  `max_gap_days=45`. The strict truth audit remains `ready=0/50` because
  identity, field semantics, as-of, coverage, and license evidence are still
  unknown; this does not block the temporary research-only inventory.
- `network_used=false`, `repository_writes=[]`,
  `research_only=true`, `BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false` remain recorded. Nothing was copied into
  `data/**` or `results/**`, and no source, Gate, backtest, shadow, or
  production permission was changed.

## QDII Candidate Expansion And History Consolidation Checkpoint (2026-08-06, historical; superseded by the 2026-08-07 checkpoint)

- This historical consolidation used the superseded five-year/1,260-row
  mechanical history contract. Its counts and hashes remain traceability
  evidence only; use the earliest-captured checkpoint above for the current
  QDII standard.

- The installed AKShare `fund_name_em()` result contained `27,421` fund rows
  and `534` names explicitly containing `QDII`. The prior local QDII inventory
  had `527` codes, all contained in that result; the expansion added exactly
  seven codes: `027450`, `027451`, `027755`, `027756`, `028041`, `028042`, and
  `028491`. Their names and the AKShare provenance record are retained under
  `D:\tmp\qdii_akshare_expand_20260806`; the QDII result SHA-256 is
  `13eaa01b951c3b8e277c3d9d949fb2685f4fd7eedd9eeeef582dbd3fb36b34e2`.
- The final no-refetch consolidation is
  `D:\tmp\qdii_all_20260806_final_plus_akshare_20260806`. Its candidate
  inventory has `534` distinct codes and its final manifest SHA-256 is
  `a497270b26e36f2e59a61a5e207ed33fb3651a2b3b4f1a65b04459af1377df74`.
  Twelve immutable fetch directories were reused: the prior `b00`–`b10`
  rounds plus the seven-code `new_round`; their scorecards total `534`
  targets, `531` selected host-verified bodies, and `3` prior transport/body
  failures. The seven new targets each retained a verified body.
- Final temporary staging contains `157` files, with staging hash
  `f1630404e92f6c1084e1600a773bab47a1da87f5004b4d91afbae70854bc84fa`.
  The mechanical research cohort remains `READY_FOR_RESEARCH 50/50`, with
  cohort result hash
  `c16a655ad35dd20fad01b800ef22845a1cdd191d0cafb6c83b261b8d4903a1da` and
  final result hash
  `4971630a4a868f36f869cc3bb26a46fde30823306ff7e00771b9be42dd0603b5`.
- The seven new funds are too recent for the frozen history contract. Six
  yielded no explicit `unit_nav` observations; `028491` yielded only six
  observations from `2026-07-28` through `2026-08-04` (`0.021903` years).
  They were therefore retained in the candidate inventory but not staged or
  admitted by the mechanical cohort; no dates were filled, sorted into a new
  history, or joined to a predecessor/share class.
- The final strict truth audit remains `ready=0/50`, result hash
  `2ebc14c232424723e071c132c0715d36d32eeeb2edd4e00024bedd4e223dbfcf`.
  Transport and body hash are `50/50 PASS` for the audited cohort; identity,
  field semantics, as-of, coverage, and license remain `50/50 UNKNOWN`.
  `network_used=false`, `packet_assembled=false`, `repository_writes=[]`,
  `no_date_filling=true`, `no_conflict_repair=true`, and
  `no_sidecar_repair=true` remain recorded by the audit.
- The seven-code comparison against `qdii_all_20260806_b10` is
  `NO_TRANSPORT_IMPROVEMENT` with comparison hash
  `78fc8d4932822370052ce5526809aa49903fa4d0aa49bfcd25f38c2a15990751`.
  All seven transitions are `NEW_TARGET` with `SUCCESS_BODY_RETAINED`; the
  comparator's next action is parser/review of identity, field semantics, and
  as-of coverage, not another transport retry. This does not convert any
  body into official or adjusted-NAV evidence.
- This checkpoint records research-only universe coverage and immutable
  transport reuse, not an official-evidence or investment breakthrough. The
  required controls remain `research_only=true`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`. No repository data/results, source approval,
  Gate change, commit, or push occurred.

## Local QDII Completion-Library Audit Checkpoint (2026-08-06)

- The repository's local fund-history path is `core.data_fetcher` → AKShare
  `fund_open_fund_info_em` with the documented `单位净值走势`/`累计净值走势`
  indicators. The local `_libs` search found no Tushare, JoinQuant, or other
  installed library that supplies a separate long-history NAV source for
  Chinese open-ended QDII funds. The local OpenBB/yfinance material is for
  securities/ETFs and is not a substitute for open-ended-fund NAV.
- The bounded helper `scripts/repair_qdii_history.py` was reused through the
  immutable seven-code fetch round at
  `D:\tmp\qdii_akshare_expand_20260806\new_round`. Its fixed manifest SHA-256
  is `a6f6f336ffd8c27c0e96635eff751a3e9d4322929163717af090b2f53b82cfbf`;
  all seven bodies were host-verified and hash-retained, but staging is
  `0/7`: six have no explicit unit-NAV observations and `028491` has six
  observations from `2026-07-28` to `2026-08-04` (`0.021903` years). The
  comparison remains `NO_TRANSPORT_IMPROVEMENT`, hash
  `78fc8d4932822370052ce5526809aa49903fa4d0aa49bfcd25f38c2a15990751`.
- A read-only AKShare fund-overview probe confirms the new share classes have
  no historical series to reconstruct locally: `027450/027451` were issued
  2026-07-27, `027755/027756` 2026-08-10, and `028041/028042` 2026-07-24;
  their overview rows still show no成立日期/规模 value. `028491` was
  established 2026-07-29. Its apparent sibling `080006` (A share) has 3,851
  unit-NAV rows from 2010-05-26 through 2026-08-05, but it is not merged into
  `028491` because share-class substitution would change the data contract.
- Interface clarification: AKShare does have the relevant interfaces. The
  frozen documentation maps `fund_open_fund_daily_em` to current all-fund
  daily values, `fund_open_fund_rank_em("QDII")` to current QDII ranking, and
  `fund_overview_em`/`fund_info_ths` to fund metadata; only
  `fund_open_fund_info_em` supplies per-code historical NAV series. A fresh
  bounded call returned `0/0` unit/acc-NAV rows for the first six codes and
  `6/6` for `028491` (`2026-07-29`–`2026-08-05`). The interface exists; the
  missing long history is an upstream data-availability fact, not a missing
  local AKShare adapter.
- Focused verification passed: QDII repair `10`, harvester batch/compare `19`,
  truth audit `11`, official-route regression tests `58`, in-memory compile
  of five relevant Python files, and `git diff --check`. No `data/**` or
  `results/**` file was written; the controls remain unchanged.

## AKShare Research-Only Execution Checkpoint (2026-08-06, latest)

- The normalized research snapshot is under
  `D:\tmp\akshare_research_only_20260806_round1`. It reused the frozen
  50-code source manifest whose SHA-256 is
  `bab3101cb8be23732b7c63cd8095012b1bc5e5f3078717e1f609646abf0e7b7c`.
  `snapshot_manifest.json` SHA-256 is
  `6e23a3067f01440d5f7a7d797dd08f2f4558ff7e918962fb6c245e39619ec9e4`.
- All `50/50` calls to AKShare `1.18.81`
  `fund_open_fund_info_em(symbol, indicator="单位净值走势")` succeeded with
  one call per target and no retry. The snapshot retains only `date,unit_nav`,
  preserves returned date order, and applies no date filling or sorting. Row
  counts are `1,684`–`4,366`; the cross-input coverage span is
  `2007-10-09`–`2026-08-05`. Every CSV and sidecar hash was verified.
- The project catalog selected the exact fixed cohort: `READY_FOR_RESEARCH`,
  `50/50`; `cohort.json` result hash is
  `ba3d5a345cd4485025a2007bef1fa019bfad1c2175ea072cb4fcf28a1e38078e`.
  The sidecars explicitly keep source credibility `UNVERIFIED`, license and
  currency semantics `UNKNOWN`, and `production_allowed=false`.
- The existing bridge ran with the frozen defaults (`train=252`, `test=63`,
  `step=63`, `top_k_factors=4`, `cost=20 bps`, `stress=50 bps`) and produced
  `25,500` comparison rows for 50 funds, five strategies, and three cost
  scenarios. Bridge manifest SHA-256 is
  `b2a9d438305afdc1a40a36f74e5f3fc8bfb7572a002eadc49af3c19798562230`;
  canonical result SHA-256 is
  `47908b03d7ec4ee0ee43f42dc1b53c52399dcb6bd2848985aafc1204b2dddfd6`.
  Both hashes replayed identically and are linked.
- The strategy report is
  `D:\tmp\akshare_research_only_20260806_round1\strategy_comparison` with
  canonical hash
  `a1fb11c6faa2cb5c6d6f6071d181de1b144c73f6240b82c98800dfa8c8849d3e`.
  Every active strategy covered all 50 funds. OOS differences were observed
  for `factor_t` vs `momentum_120d_t` (50 funds, 663 windows),
  `factor_t` vs `hold` (50 funds, 1,650 windows), and
  `momentum_120d_t` vs `hold` (50 funds, 1,650 windows). These are frozen-input
  calculation differences only, not evidence of alpha, causality, official
  semantics, or production suitability.
- A separate offline bias diagnostic was generated at
  `D:\tmp\akshare_research_only_20260806_round1\bias_diagnostics`. It
  re-read the fixed bridge result without fetching or rerunning the backtest,
  verified the bridge manifest/result canonical hashes, the snapshot manifest
  hash, and all 50 CSV/sidecar hashes. It covers the same `25,500` rows:
  `50` funds × `33` OOS folds plus `1` holdout fold × `5` strategies × `3`
  cost scenarios. Diagnostic canonical hash is
  `9f7c223dd7e94408dbe343df60c4893655d8b47e521d0e2753ef0aad9d91e989`;
  JSON file SHA-256 is
  `725e51481aca97de36a9e2da4a15d23cae547fb8ad8f0bd5701254a7517c5aa4`;
  CSV file SHA-256 is
  `3251f8b95538054fe0c869a0893ea3e80e6b2d718382c30bcf07f87946e431ed`.
- The most important realism finding is scale, not a source-accuracy claim:
  base-cost OOS mean exposure is only about `0.0505%` for `factor_t` and
  `0.0621%` for `momentum_120d_t`, while `hold` is `100%`. Their mean OOS
  window returns are about `0.00129%`, `0.00140%`, and `0.548%` respectively;
  the corresponding across-fold compounded research diagnostics average about
  `0.043%`, `0.046%`, and `20.18%`. The active strategies therefore behave
  almost like cash under the frozen `initial_cash=100,000` and
  `base_buy_amount=10` settings; this is not evidence that the strategy has
  zero or negative real alpha.
- Internal cost sensitivity is small for those low-exposure strategies but
  large for full-exposure `hold`: base-minus-zero mean OOS return deltas are
  approximately `-0.000249%` (`factor_t`), `-0.000322%`
  (`momentum_120d_t`), and `-0.1446%` (`hold`). These are model-scenario
  differences, not the user's actual fee error. The diagnostic explicitly
  leaves unit-NAV versus total-return semantics, QDII publication delay,
  execution/settlement, stale observations, and fixed-50 selection/survivor
  bias unquantified. It does not produce one “true bias percentage”.
- The result remains `RESEARCH_DIFFERENCE_OBSERVED`,
  `research_only=true`, `BACKTEST_CREDIBILITY_BLOCKED`,
  `source_approval_status=not_approved`, `official_evidence_readiness=0/50`,
  `gate_unlock=false`, `shadow_allowed=false`,
  `optimization_allowed=false`, and `production_allowed=false`.
- This execution wrote only under the new `D:\tmp` round. It did not write
  project `data/**` or `results/**`, change any Gate, approve a source, commit,
  or push. The official truth audit remains historical and non-blocking for
  this research-only lane.

## AKShare Exploratory Checkpoint (2026-08-06, superseded by latest execution)

- The fixed 50-code exploratory audit is at
  `D:\tmp\akshare_exploratory_20260806_50funds_round1`; its input manifest is
  `D:\tmp\official_evidence_source_search_20260806_repr\round\source_round_manifest.json`
  with SHA-256
  `bab3101cb8be23732b7c63cd8095012b1bc5e5f3078717e1f609646abf0e7b7c`.
- AKShare `1.18.81` returned `SUCCESS` for all `50/50` targets through
  `fund_open_fund_info_em` with `indicator="单位净值走势"`. Every result had
  the documented columns `净值日期`, `单位净值`, and `日增长率`; dates were
  strictly increasing, unit NAV values were finite and positive, and there
  were no duplicate or invalid dates. Row counts were `1,684`–`4,366`, and
  history spans were `7.165`–`18.82` years.
- The result-level audit hash is
  `07b0ab4d7f13893e6bbf2f90e2bb53dbfeb077e58a4644e71d07908a45b7f8f9`.
  Repeated calls for `003721` and `006373` reproduced their canonical payload
  hashes. The canonical hashes are DataFrame summaries, not official response
  body hashes and not proof of source identity, as-of, coverage, license, or
  production suitability.
- The documentation reference is the project-local snapshot
  `.agents\skills\akshare\references\docs\data\fund\fund_public.md.txt`,
  page SHA-256
  `d735ad7dcf3946d5226c48137e3d8db371e8d7bb6e043c83e4353ea3aeba33ba`,
  captured at `2026-08-06T06:22:11+00:00`. The documented endpoint is the
  Eastmoney `pingzhongdata/{symbol}.js` route; AKShare remains an aggregator.
- This checkpoint wrote no project `data/**` or `results/**` files, did not
  modify the Gate, and did not promote any source. Its retained summary was
  superseded for replay by the normalized snapshot in the latest checkpoint.

## Official Evidence Charset Repair Checkpoint (2026-08-05, latest execution)

- The frozen Round42 input is
  `D:\tmp\official_evidence_qdii_20260805_round42_99fund_info_nav_complete\round`;
  manifest SHA-256 is
  `7c086a1f96943a11c0b2da10cb3949c6c54219bb1b7ca027684c283400dd226e`.
  The reassembly reused the same manifest, observation index, and 42 verified
  observation hashes; it did not fetch or mutate any raw body.
- The official body decoder now handles the observed 99fund response shape:
  a UTF-8 shell followed by an explicitly declared GB2312 document. Repeated
  assembly changed identity `6 -> 11`, field semantics `17 -> 22`, and
  structured payload records `4 -> 9`; the five recovered targets are
  `001668,004419,004420,004421,004422`. Fixed evidence output is under
  `D:\tmp\official_evidence_qdii_20260805_round42_99fund_info_nav_charset_fixed`;
  `official_records.json` SHA-256 is
  `ce810f58943515d6c1fb657634fdbe958a20463012401a52591ea1256094ea5b`, and
  `official_payload_records.json` SHA-256 is
  `f7f04e964a2ef904b8593d473feb3eb6944d63ff0a157217568fd184fba7a673`.
- The stage result remains blocked: `staged_count=0`,
  `research_only_cohort_status=BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`, result
  SHA-256 `b6956c8ff1dd24b40634e339f4da73314efee4ba27da933685f25a1021040a39`.
  The six pre-screened targets are retained as route-repair candidates, but
  the Efunds export rows are descending and are not sorted or admitted.
- The fixed-50 truth audit is under
  `D:\tmp\official_evidence_qdii_20260805_round42_99fund_info_nav_charset_fixed\truth_audit`;
  result SHA-256 is
  `8e882e7cb854b34a920f9bf8d2ab3931f546a1a8880bb45b8370be8b3e23797b`, input
  hash is `660bdd7b3844cc025e256e2ba92890b8da439295d15798b2036ea13aa8938b5d`,
  `ready=0/50`, and `input_errors=0`. All research/Gate/production controls
  remain closed.
- Verification passed: official-evidence focused tests `55 passed`, core NAV
  truth tests `48 passed`, skill validator passed, changed-file `py_compile`
  passed, and all 13 relevant Python files passed in-memory compilation.
  A full-directory `py_compile` retry could not atomically write temporary
  `.pyc` files because of the existing environment permission boundary; this
  is an environment residual, not an unreported test pass. The transport-only
  comparator recheck remains `NO_TRANSPORT_IMPROVEMENT` with comparison hash
  `b2505effb55faea4d7fe666b10362b22d5b8afc524613d3e516d9910038fcf25`.
- No Browser, login, cookies, POST, WAF bypass, `data/**`/`results/**` write,
  Gate change, source approval, commit, or push occurred.

## Browser And QDII Official Evidence Checkpoint (2026-08-05, historical; superseded by latest charset repair checkpoint)

- The in-app Browser bootstrap was attempted twice, including one fresh
  runtime reset. Both attempts failed before Browser selection with the exact
  error `Importing module "node:process" is not allowed in node_repl`.
  No Browser tab, page navigation, cookie/session inspection, login, Chrome
  fallback, config edit, or external process restart was performed. The
  Browser remains `BROWSER_BLOCKED`; this is a runtime boundary, not an
  official-route HTTP result.
- Transport observations remain separate: Python `urllib` reports configured
  proxy discovery even though all eight proxy environment variables are
  empty; WinHTTP reports `Direct access (no proxy server)`; Git has no
  configured `http.*.proxy` or `https.*.proxy`. These observations do not
  establish official-source availability.
- The fixed-list Round25 reuse diagnostic is
  `D:\tmp\official_evidence_qdii_20260805_round25_r03`, manifest SHA-256
  `a66958bfb523c8bffb73b7db976f5b4186c889ea32f4b77b61ffb05d40e55ee6`.
  It retained 50 targets and 27 routes: 26 successful responses, one
  re-used JPMorgan timeout, 27 re-used routes, and zero network routes.
  Route status, body hashes, failure reason, and target claim statuses are
  unchanged from Round24; there are no route or claim changes. The earlier
  Round25 base-manifest probe that omitted five carry-forward 99fund detail
  routes was superseded and is not the final comparison.
- Official assembly records 11 strict identity PASS, 25 field-semantics PASS,
  zero structured payloads, and leaves 214 claim fields UNKNOWN. The offline
  truth audit is at
  `D:\tmp\official_evidence_qdii_20260805_round25_r03\truth_audit_fixed50`,
  result SHA-256
  `c03ee838603a7b747826c58796bb19d5be4f12e10d28ec2f7ec05ae2822ddbb9`;
  transport/hash are `50 PASS`, identity is `50 UNKNOWN`, field semantics are
  `22 PASS/28 UNKNOWN`, and as-of/coverage/license are `50 UNKNOWN` each.
  Strict readiness remains `0/50` with
  `BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`.
- Focused official-route, assembler, and route-selector tests passed (`3`,
  `official structured-evidence tests`, and `5` tests respectively). No
  `data/**`, `results/**`, Gate, source-approval, shadow, production, commit,
  or push action occurred; all research-only controls remain unchanged.
- A read-only diagnostic of the cached Chromium/Chrome plugin
  `26.727.51351` found the extension ID
  `hehggadaopoacecdllhhajmbjkdcmajg` and the shared host manifest file, but
  did not establish a usable browser connection. `installed-browsers.js`
  detected Microsoft Edge but not Google Chrome; Chrome's user-data path was
  unavailable, and the Edge extension check also returned no usable user-data
  directory. The native-host check reported the manifest file exists but the
  expected Windows registry key is missing. The browser-process check could
  not determine running state because `tasklist` returned access denied. No
  browser window was opened, no extension/native-host repair or reinstall was
  attempted, and no external process was restarted. The cached plugin is
   therefore not a viable replacement in the current host state; the QDII
   audit remains blocked at Round25.

## Official Evidence Route-Repair Checkpoint (2026-08-05, historical; superseded by latest charset repair checkpoint)

- The bounded two-target route round is frozen at
  `D:\tmp\official_evidence_qdii_20260805_offline_route_inventory_final`.
  It contains 11 PASS routes: 10 immutable reuses and one new no-login GET.
  The new route is the exact same-origin `ftsfund` history fragment for
  `021842`; its raw body SHA-256 is
  `d67fb04879eb0d02e2279c90c20eb6e08a709540cd0d6152e5209eae53496534`.
- The official evidence assembler records identity and field semantics PASS
  for both `012922` and `021842`. The HTML table route observes the explicit
  headers `单位净值` and `累计净值` over `2026-07-21` through `2026-08-03`
  for 10 rows. Both targets retain `as_of=UNKNOWN`,
  `coverage=UNKNOWN` at the official-claim layer, and `license=UNKNOWN`.
- The final offline truth audit is at
  `D:\tmp\official_evidence_qdii_20260805_offline_route_inventory_final\truth_audit`;
  target set is exactly `012922,021842`, input hash is
  `be2e097b074e16bf1a3442094f9f168c476ceed0cc4302377c8076087f1a54ec`, and
  result hash is
  `9316e67e9066dc05ed14daf4d74b5c2ae49616747989c6ccbb9e2860546dec11`.
  Transport, field semantics, and CSV hashes are PASS for both; coverage
  fails the five-year threshold, while identity/as-of/license remain UNKNOWN.
  `ready=0`, `BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`, and all research/Gate
  controls remain unchanged.
- The root and observation SHA-256 manifests were independently verified.
  Official-route focused tests report `37 passed`; Python compilation and
  skill validation pass. No Browser action, source approval, Gate change,
  `data/**`/`results/**` write, commit, or push occurred.

## Local Official API Checkpoint (2026-08-05)

- Round26 remains the frozen 50-target official round at
  `D:\tmp\official_evidence_qdii_20260805_round26_r02`; its cohort truth audit
  is `ready=0`, with transport/hash `50 PASS`, identity/as-of/coverage/license
  `0 PASS`, and `BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`.
- A bounded Round27 route repair at
  `D:\tmp\official_evidence_qdii_20260805_round27_local_api` fetched `13/13`
  routes (`11` network, `2` reused) for target `000041`. The frozen official
  detail body explicitly binds `zoust_all.js` to `ShowData`,
  `danweijingzhiName`, and `leijiJingzhiName`; the JSON body contains `4315`
  paired unit/cumulative values from `2007-10-12` through `2026-08-03`.
  Structural checks found unique increasing dates, positive values, and a
  maximum date gap of `12` days. This is observed source coverage, not a
  completeness or as-of proof.
- The revised local assembler records `000041` as
  `identity=PASS`, `field_semantics=PASS`, with `as_of=UNKNOWN`,
  `coverage=UNKNOWN`, and `license=UNKNOWN`. Its derived records hash is
  `2c0102f2b005848a08136de6dbd93c8b4c1445fbaa4b1cb635d36d5bac34115e`.
  The exact `?source=click` history/dividend/announcement links were tested
  in `D:\tmp\official_evidence_qdii_20260805_round27_query_links`; their body
  hashes matched the no-query generic shell, so no event evidence was admitted.
- Re-running the 50-target offline truth audit with the revised Round26
  records at
  `D:\tmp\official_evidence_qdii_20260805_round26_r02\truth_audit_after_local_api_parser`
  produced result hash
  `757c90089a10b8900093bf2e6e2e161167340b65d534f129259f9c368eec4e46` and the
  same `ready=0/50` outcome. The official record improvement therefore does
  not bypass missing source metadata in the local Eastmoney-derived sidecars,
  as-of evidence, coverage completeness, or license evidence.
- The local official-evidence tests pass (`19` focused tests), and no
  `data/**`, `results/**`, Gate, source approval, shadow, production, commit,
  or push action occurred. Research-only controls remain unchanged.

## Playwright MCP Alternative Checkpoint (2026-08-05)

- The exposed Playwright MCP tools passed a read-only smoke test without any
  project configuration change: they opened the public
  `https://github.com/microsoft/playwright-mcp` page and found its repository
  content, then opened the public `https://www.efunds.com.cn/` page and read
  its page title and visible text. No login, cookie/session inspection, file
  upload, or external process action occurred.
- GitHub's repository-search page returned HTTP 429 during the same test;
  this is a GitHub rate-limit response, not a Playwright connection failure.
  The Playwright path is usable for agent resource browsing, while any QDII
  evidence still requires the bounded URL, response-hash, source-identity,
  semantics, as-of, coverage, and license audit workflow.

## NAV Factor Calculation Optimization Checkpoint (2026-08-05)

- A semantics-preserving P1 optimization was applied in
  `core/factor_utils.py`: finite NAV arrays now reuse their existing buffer;
  the existing filter remains active for `NaN`/`Inf` inputs; drawdown segment
  detection, drawdown frequency, monthly returns/streaks, and maximum
  drawdown duration use NumPy operations instead of Python loops. Factor
  formulas, thresholds, input ordering, and `float` conversion were kept
  unchanged.
- `tests/test_nav_integrity.py` now covers drawdown/monthly-segment parity and
  finite fast-path versus non-finite filtering parity.
- On the fixed five-fund sample (`000043`, `000103`, `000290`, `000342`,
  `001063`), `2021-07-15` through `2026-06-25`, 12 folds, 900 rows, and 360
  real `run_t_trading` calls, the pre-change median was `33.415370s`. Three
  post-change runs were `32.498081s`, `32.573847s`, and `32.350014s`, with a
  post-change median of `32.498081s` (about `2.7%` faster). The manifest hash
  is `a0c9b99c22181975f41fddc92e624f511d346cc016e28afc4fc5955e1dea5d23` and
  the result hash is
  `7deef5b06e9792d7cf4116f344294bcc8f86b3cdab150f511d8badc7b26394b2`,
  identical before and after the optimization. Therefore the observed
  result-level calculation error is zero for this fixed replay; ordinary
  floating-point residual risk remains only for untested inputs and is not a
  reason to promote the blocked research result.
- Verification passed: focused NAV tests reported `63 passed`, target-module
  `py_compile` passed, and the single-fold profile completed in `4.476057s`.
  No `data/**` or `results/**` write, Gate change, commit, or push occurred;
  `BACKTEST_CREDIBILITY_BLOCKED` remains active.

## Runtime Resume Checkpoint (2026-08-05, current execution)

- P0 official-evidence work remains stopped at Round24's
  `DISCOVERY_EXHAUSTED_NOT_READY`; strict readiness stays `0/50`. No new
  official route, source approval, Gate action, or `data/**`/`results/**`
  write was attempted.
- A fresh read-only cohort diagnostic was recorded at
  `D:\tmp\qdii_strategy_comparison_20260805_resume\diagnostic\cohort_diagnostic.json`;
  its SHA-256 is
  `bf6eb276531d5675e8a9983e76793c3ee36a035fad1ee70a379582bc801a82d8`.
  It reports `READY_FOR_RESEARCH` with 57 eligible codes. The bounded runtime
  sample is the first five in the stable sorted diagnostic order:
  `000043`, `000103`, `000290`, `000342`, and `001063`.
- Three identical-input, no-cProfile runs used the default
  `core.trading.run_t_trading` executor, the same source metadata, the same
  `2021-07-15` through `2026-06-25` window, 12 folds, and base daily-path
  retention. Each produced 900 comparison rows and 360 real executor calls;
  wall times were `31.578491s`, `34.222101s`, and `33.415370s`, with median
  `33.415370s`. All three runs share manifest SHA-256
  `a0c9b99c22181975f41fddc92e624f511d346cc016e28afc4fc5955e1dea5d23` and
  result SHA-256
  `7deef5b06e9792d7cf4116f344294bcc8f86b3cdab150f511d8badc7b26394b2`.
  This is a stable research-only baseline, not a speedup claim or a credible
  backtest result.
- The fresh single-fold profile is
  `D:\tmp\qdii_strategy_comparison_20260805_resume\profile_single_oos01\profile_summary.json`
  (SHA-256
  `1a9f73fd97c8081bcb380de6beab0c33eca72c29523c0f845e3dc9de76847711`). It
  used `oos_01`, code `000043`, the same five-fund sample and date window,
  and 1,200 profiling dates. Profile wall time was `4.562380s`:
  `build_training_observations` took `2.705345s`,
  `compute_visible_factors` accounted for `3.220s` cumulative,
  `compute_nav_factors` for `1.835s`, and `_hurst_dfa` for `1.243s`.
  The profiled real `run_t_trading` stage was only `0.056337s`; first-call NAV
  validation is not the current dominant cost in this sample.
- The first profile invocation passed a `cohort_diagnostic` artifact where
  the tool requires a `NAV_RESEARCH_ONLY_COHORT` declaration and failed
  closed with `BLOCKED_COHORT_DIAGNOSTIC_ERROR`; it produced no profile
  evidence. A derived declaration at
  `D:\tmp\qdii_strategy_comparison_20260805_resume\cohort.json` (source
  diagnostic SHA-256
  `bf6eb276531d5675e8a9983e76793c3ee36a035fad1ee70a379582bc801a82d8`) fixed
  the invocation without changing source data or strategy code.
- Controls remain `research_only=true`, `BACKTEST_CREDIBILITY_BLOCKED`,
  `gate_unlock=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`. No commit or push
  was performed.

### Historical next action (superseded by Current TODO above)

1. Treat the median above as the current five-fund default-executor baseline.
   If runtime engineering resumes, make at most one semantics-preserving
   change around repeated factor snapshots, then rerun the same parity tests,
   profile input, and three-run timing tuple before claiming any improvement.
2. Keep P0 at `0/50` and do not reopen official evidence until Browser or
   transport state changes, or a separately authorized finite route becomes
   available.

## Strategy Comparison And Runtime Handoff (2026-08-05, session close)

- The fixed 50-fund research-only strategy comparison completed over the
  common window `2019-06-04` through `2026-07-29`. The bridge artifacts are
  under `D:\tmp\qdii_strategy_comparison_20260804_r01\full_compact_cached`;
  manifest SHA-256 is
  `706fdfe41bf2a979963b5112370cce1cfb719356c706918d33290f4a6bdf0495` and
  result SHA-256 is
  `b2b35f22168a0ff1655addacd3b235147ff560c89580187ea069a75874b8f84a`.
- The report is under
  `D:\tmp\qdii_strategy_comparison_20260804_r01\report` with status
  `RESEARCH_DIFFERENCE_OBSERVED` and canonical report hash
  `71883e71a350f847c5c977834d104aa406ed38ab84f081dc4c3dad532c1d09c6`.
  It covers 50/50 funds. OOS differences were 50/50 funds for all three
  pairs; result-different windows were 526 for
  `factor_t` vs `momentum_120d_t`, and 900 for each pair against `hold`.
- Exact report replay was completed under
  `D:\tmp\qdii_strategy_comparison_20260804_r01\report_replay`. Its
  `replay_check.json` has `match=true`; report, CSV, and Markdown byte hashes
  match the original. The CSV has 151 lines, all 50 source records are
  verified, and all 5,700 nested left/right comparison locators resolve to
  the matching fund code in the 14,250 bridge comparison rows.
- The first replay attempt intentionally failed the parity check because it
  omitted the original `--start/--end`, historical funds-universe, and
  official-evidence provenance arguments; only `window` and `input_artifacts`
  differed, and the strategy rows did not. Re-running with the exact
  provenance tuple closed the check. This is now a required replay guardrail
  in `quant-strategy`.
- Runtime diagnosis remains research-only. The latest single-fold cProfile
  artifact is
  `D:\tmp\qdii_strategy_comparison_20260804_r01\profile_5fund_after\profile_summary.json`:
  cProfile wall time `13.001450s`, `run_t_trading` stage `7.409038s`, with
  `resolve_nav_basis`/validation and deep-copy work at the top of the
  profiled call tree; factor training was `3.392431s`. The completed
  no-cProfile five-fund benchmark is
  `profile_benchmark_after\profile_summary.json`, `59.562159s`, with the
  same result hash `93377e0c8cc67392356084f23a9a01ef0d5b127d28f0eb7aaa36891c3c3ae2`.
  This is a reproducible result identity, not proof of an end-to-end speedup;
  one timing was slower than the earlier `45.106011s` measurement and needs
  repeated identical-input medians before calling it a regression or gain.
- Verification at session close: 78 focused tests passed; official route,
  fetch-reuse, and assembler helper tests passed; the project-local
  `official-evidence-source` skill passed `quick_validate.py`; target
  modules passed `py_compile`; and `git diff --check` passed. No `data/**`,
  `results/**`, commit, push, Gate, source-approval, shadow, or production
  action occurred. Python processes were stopped/absent at handoff.
- CodeGraph was attempted before affected-file inspection but its transport
  returned `Transport closed`; only narrow direct reads were used for the
  strategy/skill files, with no claim that the unavailable index supplied
  architecture evidence.

### Historical next actions (superseded by Current TODO above)

1. Keep official evidence readiness at `0/50` and continue only the bounded
   P0 evidence round when work resumes.
2. For P1 runtime work, repeat the same five-fund/1,200-date no-cProfile
   default-executor benchmark enough times to obtain a stable median, then
   use a fresh single-fold profile to investigate repeated
   `compute_visible_factors`/`compute_nav_factors` and first-call NAV
   validation. Preserve strategy mathematics, as-of boundaries, provenance,
   and result hash.
3. Do not start another full 50-fund replay merely to measure speed. On
   resume, use the improved `quant-strategy` fast-stop/replay checklist and
   record one next bounded action before running it.

This handoff supersedes older runtime notes below that said no full 50-fund
comparison had been claimed; the official-evidence queue and all Gate/no-write
constraints remain active.

## Runtime Optimization Checkpoint (2026-08-04, latest execution)

- The bounded default-executor replay used the same diagnostic cohort and
  source metadata as the benchmark baseline: `000043`, `000103`, and `000290`,
  1,200 dates (`2021-07-15` through `2026-06-25`), 12 folds, 540 comparison
  rows, and 216 real `run_t_trading` calls (three cost scenarios, two
  strategies, three funds, and twelve folds).
- It completed in `48.892101` seconds with
  `BACKTEST_CREDIBILITY_BLOCKED`. The result hash remained
  `7619ccd738f8b054b31ef886692a84ba1f1fbf7b1fe08c2b74c4a8654a23e569`.
  `research_only=true`, `gate_unlock=false`,
  `optimization_allowed=false`, and `production_allowed=false` remained
  unchanged.
- The prior single-fold cProfile remains the hotspot reference: 10.160700
  seconds for `oos_01` / `000043`; `build_training_observations` was
  5.873253 seconds, `fit_factor_model` 2.206681 seconds,
  `build_factor_t_scores` 1.379041 seconds, and the real T execution
  0.623001 seconds. The current remaining local work is repeated factor
  snapshot computation (`compute_nav_factors`) and ordinary aggregation/copy
  overhead; no full 50-fund replay is claimed.
- The fixed five-fund `_benchmark_executor` run remains a factor-pipeline-only
  measurement: 52.255312 seconds, 900 comparison rows, and result hash
  `431a484e06c925b3da565fadd6f6452175a68bcd2b305cd23257ec5dde090472`.
  It must not be presented as end-to-end `run_t_trading` timing.
- Verification for this checkpoint: the exact-input default-executor replay
  completed without repository writes; the existing focused bridge/trading,
  profile, and factor-parity evidence remains valid for the unchanged code
  tree. No source approval, Gate action, parameter optimization, shadow,
  production action, commit, or push was performed.

## QDII Research Bridge Performance Checkpoint (2026-08-04, earlier baseline)

- The research-only bridge now passes the frozen staging NAV mapping into the
  default `run_t_trading` executor. When an in-memory mapping is provided, the
  executor does not reload NAV from the repository; Series inputs remain
  supported through an explicit `nav` frame adapter. Custom executors keep
  their existing call shape.
- The bridge reuses the existing `core.factor_utils._hurst_dfa` implementation
  through `compute_nav_factors(..., hurst_value=...)`, and its Spearman helper
  now uses NumPy average-rank arrays while preserving tie semantics.
- Final bounded profile: 3 funds (`000001`, `000011`, `000017`), 17 folds,
  765 comparisons, `BACKTEST_CREDIBILITY_BLOCKED`, 117.6 seconds and about
  134 million calls. Hurst is no longer a top hotspot; remaining local
  hotspots are `run_t_trading` (~49.2s), `_factor_stats` (~43.4s), DataFrame
  indexing, and result deep copies. Do not start the full 50-fund replay until
  the remaining runtime is deliberately assessed.
- Verification for this execution: 64 focused bridge/trading tests and 57
review/profile tests passed with 5 existing NumPy warnings; targeted
modules passed `py_compile` and `git diff --check`. No `data/**` or
`results/**` writes, source approval, Gate action, parameter optimization,
shadow, production action, commit, or push was performed. Controls remain
`research_only=true`, `BACKTEST_CREDIBILITY_BLOCKED`,
`source_approval=false`, `adjusted_nav_source_approved=false`,
`gate_unlock=false`, `optimization_allowed=false`, `shadow_allowed=false`,
  and `production_allowed=false`.

## Earlier Runtime Diagnosis Checkpoint (2026-08-04, superseded timing)

- A full-run cProfile attempt using the bounded 3-fund/1,200-date input was
  stopped by the 244-second command timeout without a report or manifest. It
  is an instrumentation timeout, not a completed replay or a strategy result.
  Use single-fold cProfile for hotspot attribution and the no-cProfile
  bounded benchmark for end-to-end timing.
- The fresh diagnostic sample exposed `000043`, `000103`, and `000290`; a
  historical `000001` profile code was no longer eligible and was rejected.
  Profile commands must select codes from the current diagnostic rather than
  hard-coding an older staging snapshot.
- On `oos_01`, code `000043`, 3-fund/1,200-date input, the single-fold run
  changed from 22.675675 seconds to 10.160700 seconds after replacing
  `_factor_stats` inner DataFrame slicing/dropna with one numeric NumPy
  matrix, per-date index groups, and finite masks. The `_factor_stats` stage
  changed from 15.149605 to 2.206681 seconds; T execution remained 0.634025
  to 0.623001 seconds. Date grouping, NaN/inf filtering, ties, and public
  behavior were preserved.
- The no-cProfile bounded benchmark completed 5 funds, 1,200 dates, 11 OOS
  windows plus one holdout, and 900 comparisons in 52.255312 seconds. Its
  result hash is
  `431a484e06c925b3da565fadd6f6452175a68bcd2b305cd23257ec5dde090472` and
  status remains `BACKTEST_CREDIBILITY_BLOCKED`.
- A direct old-vs-new `_factor_stats` comparison on the current `oos_01`
  observations (1,160 rows, 30 factors) returned `equal=true`. Verification
  for this change: 73 focused bridge/profile/T-trading tests passed,
  modified modules passed `py_compile` and `git diff --check`. No
  `data/**`/`results/**` writes, source approval, Gate action, parameter
  optimization, shadow, production action, commit, or push occurred.

## Current Execution Queue (2026-08-04, historical; superseded by Current TODO above)

This queue is retained for provenance. The canonical queue at the top of this
file supersedes it; historical records remain useful evidence, but do not
reopen their actions unless the canonical queue promotes them.

### Handoff status

- Implementation is **verified** locally; independent orchestrator acceptance
  has not been assigned. The latest default-executor bounded replay is the
  authoritative runtime evidence, not the factor-only benchmark.
- The latest run used `000043`, `000103`, and `000290`, 1,200 dates, 12 folds,
  540 comparison rows, and 216 real `run_t_trading` calls. It took
  `48.892101` seconds and reproduced result hash
  `7619ccd738f8b054b31ef886692a84ba1f1fbf7b1fe08c2b74c4a8654a23e569`.
- Focused bridge/NAV tests: `39 passed`; skill validation, target-module
  `py_compile`, and scoped `git diff --check` also passed. No repository data
  or result path was written by this execution.

### Closed in the current execution

- The frozen 50-code mechanical research cohort is usable for diagnostics only;
  strict source-evidence readiness remains `0/50`.
- The research bridge now uses one frozen staging NAV mapping for factor input
  and default T execution. The earlier bounded profile completed 17 folds and
  765 comparisons in 117.6 seconds; the latest exact-input default-executor
  timing is recorded above. No full 50-fund replay was claimed.
- The runtime diagnosis identified and mitigated repeated NAV loading, the
  scalar R/S Hurst hotspot, pandas rank overhead, and the `_factor_stats`
  DataFrame slicing hotspot. The current bounded sample's remaining work is
  repeated `build_training_observations`/`compute_visible_factors` work and
  ordinary aggregation/copy overhead; no full 50-fund replay is claimed.
- The memory and `quant-strategy` skill handoff updates are complete. The skill
  now requires identical provenance inputs when comparing timings or result
  hashes, because omitted cohort/metadata changes serialized output identity.

### Next actions, in order

1. **P0 — Evidence closure:** continue only bounded, immutable official-evidence
   rounds for target-local identity/manager binding and the missing field
   semantics, first-visible/as-of, historical coverage/events, and license
   claims. Reuse prior bodies only after manifest, path, byte-length, and
   SHA-256 checks.
2. **P1 — Runtime assessment:** if performance work resumes, use a fresh
   single-fold cProfile on the same eligible codes and provenance inputs to
   investigate repeated `compute_visible_factors`/`compute_nav_factors` work.
   Make one semantics-preserving change at a time, rerun parity tests, and
   compare the same default executor. Do not start a complete replay merely
   to measure speed; do not lower cohort/history thresholds or drop
   observations.
3. **P1 — Verification upkeep:** after any bridge or skill change, rerun the
   focused bridge/trading/profile boundary, `py_compile`, `git diff --check`,
   and the bounded profile when the performance path changes. Record inputs,
   folds, comparisons, elapsed time, and top cumulative functions.
4. **P2 — Environment cleanup:** obtain directory ACL information before
   touching `_codex_pytest_tmp` or other permission-blocked residues. Do not
   repeatedly delete them and do not treat them as research inputs or results.
5. **Admission decision:** only after independent evidence admission reaches
   the required cohort may the project revisit source approval, adjusted-NAV
   admission, or any Gate decision. That step is not currently authorized.

### Standing no-go constraints

- No source approval, adjusted-NAV promotion, Gate unlock, strategy-parameter
  optimization, shadow, production, trading, commit, or push.
- No writes under `data/**` or `results/**`; bounded artifacts belong under
  `D:\tmp` only. A long run without its manifest/result artifacts is
  incomplete and must not be described as a completed replay.

## Latest Working-Tree Checkpoint

Checkpoint: `2026-08-03`, after the three-group local commit history and the
research-chain implementation review.

- 本次整理产生的三个本地提交是：
  - `8c31ace` — `feat(nav): add bounded NAV evidence and interface tooling`
  - `9c1246f` — `feat(research): add reproducible backtest and personal strategy contracts`
  - `5e58cb8` — `chore(repo): add execution rules and local tooling`
- `master` is ahead of `origin/master` by 3 commits; the three commits have
  **not** been pushed. GitHub still points to `13f0678`.
- The tracked worktree is intentionally dirty: the research-chain repair,
  optimizer refactor, skill updates, and focused tests remain uncommitted. The
  intentionally untracked `logs/` (55 entries), local `data/` (18 files), and
  `tools/_gen_mtool_codex_router.py` were preserved. No local data, logs,
  results, reports, temporary directories, or configuration files were deleted.
- The present memory cleanup is not part of those three commits and is not
  being staged, committed, or pushed automatically.
- Product and financial boundaries are unchanged:
  `BACKTEST_CREDIBILITY_BLOCKED`, `source_approval=false`,
  `adjusted_nav_source_approved=false`, `gate_unlock=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.

This checkpoint supersedes older Git-status statements below. Dated sections
remain historical records and are not instructions unless explicitly promoted
into the current execution list.

## Official Evidence Source Skill Checkpoint (2026-08-04, current)

This is the current bounded official-evidence workstream. It supersedes the
narrow 2026-08-02 “do not pursue official manager/CSRC evidence” decision only
for this user-authorized discovery/transport audit. It does not authorize
source approval, research-input cutover, Gate changes, optimization, shadow,
production, or any write under data/** or results/**.

### Current state

- Project-local skill only:
  .agents/skills/official-evidence-source/. It is not installed globally.
- Scope is fixed at 50 QDII targets, allowlisted official hosts, bounded
  read-only GET/HEAD observations, immutable rounds, and D:\tmp artifacts.
  No POST, login, cookies, credentials, WAF bypass, or Chrome fallback.
- Stop state remains PARTIAL_OFFICIAL_EVIDENCE.
- Strict truth-audit readiness remains READY_FOR_UNIT_NAV_RESEARCH=0/50.
- Controls remain research_only=true, BACKTEST_CREDIBILITY_BLOCKED,
  source_approval=false, adjusted_nav_source_approved=false,
  gate_unlock=false, optimization_allowed=false, shadow_allowed=false, and
  production_allowed=false.

### Skill changes completed

- SKILL.md now requires prior-round candidate selection before creating a new
  manifest, exact target/domain/hash preservation, browser-blocker separation,
  and explicit catalog binding rules.
- select_target_routes.py and its focused test conservatively reject
  non-HTTPS, non-allowlisted, non-exact-code, trade/login, missing-hash,
  template-only, and frozen-route candidates.
- assemble_official_records.py now audits successful fund_catalog_candidate
  bodies using only one local JSON/JavaScript object or one HTML table/list
  row. It never joins fields across objects or a page-wide window. Numeric
  manager IDs and manager footers remain UNKNOWN; catalog raw bodies stay
  referenced by path/SHA rather than being duplicated in the derived payload
  index.
- Focused assembler coverage now includes same-object manager binding,
  split-object rejection, same-row HTML binding, footer rejection, and
  code-keyed JavaScript objects.

### Frozen evidence rounds

- Round19:
  D:\tmp\official_evidence_qdii_20260804_round19;
  manifest SHA-256
  e8bc3c0157e90b69a47d622ed66380b54d5017883d8a44179c188dfda1bf99b0;
  27 routes / 26 PASS. E-Fund and Guofu identity routes closed; Southern
  002400–002403 have code/name/share-class and field observations but
  manager/strict target binding remain incomplete.
- Round20:
  D:\tmp\official_evidence_qdii_20260804_round20;
  manifest SHA-256
  8802705f587ac2fa1e6f281e254b8efef8cf49179ed18fbc3d6bc52b09e32503;
  27 routes / 26 PASS. Five 汇添富 detail pages bind code/name/share class/
  manager; assembler snapshot was identity 11/50, field semantics 24/50.
- Round21:
  D:\tmp\official_evidence_qdii_20260804_round21;
  manifest SHA-256
  b34ada442e2741cb79d82aa2c77cde2a7c19ea0f097ae96ad1e82f8b8375d63b;
  37 routes / 37 PASS. Template probes reached several official catalogs;
  富国 007140 returned HTTP 200 but did not close identity. The assembler
  snapshot was identity 20/50, field semantics 36/50, with 194 unknown
  claims.
- Round22:
  D:\tmp\official_evidence_qdii_20260804_round22;
  manifest SHA-256
  431e69e9430bc9516ece435bd0dfdf2f2da934dfa9ab4bd71e359b98d8a24d2d;
  30 routes / 28 PASS / 2 HTTP 403 (chinaamc.com/fund/ and
  huaan.com.cn/funds/). Six official catalog bodies are now retained in the
  derived payload index. The 广发 catalog locally binds 11 target
  code/name/share-class records, but exposes only numeric fManager IDs, so
  strict identity does not increase. 国泰、嘉实、南方、融通、富国 catalog
  bodies currently add no assembler target binding. Latest round22 assembly
  summary: identity 6/50, field semantics 25/50, unknown claims 219.

- Round23:
  D:\tmp\official_evidence_qdii_20260804_round23;
  manifest SHA-256
  82f2029a22be700a329399241ee29346d528885a705ccbcf136ecde81e16d78b;
  27 routes / 26 PASS / 1 TRANSPORT_ERROR (JPMorgan homepage timeout).
  The five routes selected from round22's frozen homepage observation closed
  target-local identity for `001668`, `004419`, `004420`, `004421`, and
  `004422`; no prior identity record regressed. Assembly reports identity
  11/50, field semantics 25/50, structured payload 0, and 214 unknown claims.
  Official-record SHA-256 is
  `af4aa8ea82af47452ea7f466583e36350b7125825ad64a522fd30bb08d2753eb`;
  observation-index SHA-256 is
  `61521e329e66974819db3970f2b4e14a2a9e151e84c8ef000b57abd75b4c097d`.

The round23 fixed-50 truth audit is at
`D:\tmp\official_evidence_qdii_20260804_round23\truth_audit_fixed50` with
result hash
`26433a8fec9c9ddeb189d456c2a3e21eb9037d6facd1c44e8b07da58245e8164`.
Transport and hash are `50/50 PASS`; field semantics are `22/50 PASS`;
identity, as-of, coverage, and license remain `50/50 UNKNOWN`. Readiness is
still `0/50`, with `BLOCKED_INSUFFICIENT_ACCEPTED_COHORT` and all Gate flags
false. A second assembly from the unchanged round23 manifest/index produced
byte-identical official records, as-of records, payload index, and gap log.

The cross-round independent identity evidence is approximately 25/50 when
round20 and round21 observations are considered together, but strict readiness
is still zero because target-level manager binding, as-of, coverage, and
license requirements are not closed.

### Verification completed for this checkpoint

- test_assemble_official_records.py: PASS.
- test_select_target_routes.py: 5/5 PASS.
- py_compile for the changed assembler/test modules: PASS.
- quick_validate.py for .agents/skills/official-evidence-source: Skill is
  valid.
- Round22 was reassembled from its unchanged manifest/index with --overwrite;
  no repository data/result path was written.
- Round23 was fetched, assembled, and audited without repository writes. The
  focused official structured-evidence tests, selector tests, `py_compile`,
  Skill `quick_validate.py`, and the byte-identical reassembly comparison all
  passed. The Browser startup blocker remains the exact invalid agent-role
  error recorded in the prior Browser checkpoint.

### Historical prioritized TODO (superseded by Current TODO above)

1. Continue only with a new immutable, bounded official round for targets
   whose code/name/share-class/manager binding is still missing. Reuse prior
   bodies only after manifest, relative path, byte length, and SHA-256 checks.
2. Investigate why the round22 catalog bodies for 国泰、嘉实、南方、融通、
   富国 do not yield a target-local binding; accept a result only when the
   same object/row contains the required fields. Do not infer from route
   codes, filenames, manager IDs, page footers, or catalog expectations.
3. After any parser change, rerun focused assembler tests, selector tests,
   py_compile, quick_validate.py, and a read-only assembly comparison.
4. Separately close field semantics, first-visible/as-of/revision, historical
   coverage/calendar/events, and license evidence. Observed XLS rows or HTTP
   200 responses alone are not completeness or permission proof.
5. Only after all target-level evidence and independent admission review pass
   may the project revisit source approval or Gate state; that decision is
   outside this skill.

### Explicitly forbidden in this workstream

- No source approval, Gate unlock, adjusted-NAV admission, optimization,
  shadow, production, trading, backtest, or data promotion.
- No writes under data/** or results/**; no commit or push.
- No POST/login/cookie/credential/WAF bypass and no site-wide crawler.

## 2026-08-04 Official Evidence Source Round23

- Status: **PARTIAL_OFFICIAL_EVIDENCE**. The bounded round used the existing
  user-authorized 50-code QDII scope, allowlisted official hosts, and one
  sequential no-login GET per frozen manifest. It wrote only under `D:\tmp`.
- Candidate selection was performed from round22's frozen homepage body before
  manifest creation. It selected exactly five same-origin HTTPS routes for
  `001668`, `004419`, `004420`, `004421`, and `004422`; 2,231 other candidates
  were rejected by the selector's fail-closed rules.
- The only non-PASS observation was a JPMorgan homepage read timeout. It has no
  retained body and does not change any target claim. The five 99fund detail
  bodies bind code, name, share class, and manager in the same target-local
  page; first-visible/as-of, coverage, events, and license remain UNKNOWN.
- The fixed-50 offline truth audit remains `READY_FOR_UNIT_NAV_RESEARCH=0/50`,
  `research_only=true`, `BACKTEST_CREDIBILITY_BLOCKED`,
  `gate_unlock=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- Next action: compare the remaining target-level gaps and select only new
  candidates from the immutable round23 homepage observations for a separately
  bounded follow-up round. Keep all unsupported claim categories UNKNOWN; do
  not approve the source, promote NAV fields, unlock a Gate, optimize, shadow,
  produce, commit, or push.

## 2026-08-04 Official Evidence Source Round24

- Status: **DISCOVERY_EXHAUSTED_NOT_READY**. The fixed 50-code QDII scope and
  the round23 allowlisted homepage observations were reused without expanding
  domains, crawling, login, cookies, POST, WAF bypass, or Chrome fallback.
  Browser remains `BROWSER_BLOCKED` with the previously recorded invalid
  agent-role configuration error.
- Candidate extraction from the frozen round23 `observations/index.json`
  produced `2,221` finite candidates, but the strict selector selected `0`
  new routes: `trade_or_auth_route=752`,
  `not_exactly_one_target_code=1,235`, `already_frozen_route=7`,
  `not_https_url=108`, and `host_not_allowlisted=119`.
- To prevent an empty-candidate manifest from dropping round23 evidence, the
  five existing 99fund detail routes for `001668`, `004419`, `004420`,
  `004421`, and `004422` were carried forward unchanged. They are not new
  evidence. The final immutable round is
  `D:\tmp\official_evidence_qdii_20260804_round24_r02` with `50` targets and
  `27` routes; its manifest SHA-256 is
  `38617e8a6c61b20a14c3c6f819e1e34fc54d1d7935f50b9d00907a78be421bc9`.
- `fetch_official_routes.py --reuse-from` revalidated and reused all `27`
  round23 observations: `26 PASS`, `1 TRANSPORT_ERROR` (the known JPMorgan
  homepage timeout), `network_route_count=0`, and `reused_failure_count=1`.
  Every selected body passed path, byte-length, SHA-256, and final-host checks;
  the failed observation retained no body.
- Round24 artifacts are: observation index SHA-256
  `793d97abe01e289dc9aef44376889ae6c0af85447ef51166fffd289c294fcf44`,
  `official_records.json` SHA-256
  `88bd63d1363f663d220f9acbd1c3825d7f1d27ee8a9ae9a3a3cbee0b350c6a27`,
  `as_of_records.json` SHA-256
  `78725b9e8f0c2a3d8cf22303aefa8c20126adf412f0842e0ae5a7c75c8e8caab`,
  `official_payload_records.json` SHA-256
  `fd839409267c032747811325a66fd7d08a73c14b19f1aa74d3c34034b43cf0db`,
  and `evidence_gap_log.md` SHA-256
  `753b04ded3cac6b3697d0c6730faaadac5a1082b6e4d02b9ab0fec478c2e7268`.
  Assembly remains identity `11/50`, field semantics `25/50`, structured
  payload `0`, and `214` unknown claims.
- The fixed-50 audit is at
  `D:\tmp\official_evidence_qdii_20260804_round24_r02\truth_audit_fixed50`;
  its deterministic result hash is
  `211d26ee0d4c29e5fc4155d19b4400b57d6d891505e89e990dc407706e8b59a9`.
  Transport and hash remain `50/50 PASS`; field semantics are `22/50 PASS`;
  identity, as-of, coverage, and license remain `50/50 UNKNOWN`. Readiness is
  `READY_FOR_UNIT_NAV_RESEARCH=0/50` with
  `BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`.
- The round comparison is at
  `D:\tmp\official_evidence_qdii_20260804_round24_r02\comparison\round23_vs_round24.json`
  with SHA-256
  `9ef4e5a51601a2629e23c00f3f0fe89f39ec388b83883791ae0c8455929a676e`.
  It reports `0` route changes and `0` identity regressions; official claim
  counts and truth-audit category counts are unchanged from round23. An
  unchanged-input round23 reassembly was byte-identical for all four evidence
  artifacts, and a round24 audit replay was byte-identical with the result
  hash above.
- Verification for this round: selector/fetch-reuse/assembler tests `16
  passed`; `tests/test_nav_truth_audit.py` `7 passed`; four scoped modules
  passed `py_compile`; official-evidence Skill `quick_validate.py` reported
  `Skill is valid`; integrity, deterministic audit, reassembly, comparison,
  and `git diff --check` checks passed. Only this memory ledger was written in
  the repository; no `data/**` or `results/**` path was written, and no
  source approval, adjusted-NAV admission, Gate, optimization, shadow,
  production, commit, or push occurred.
- Next bounded action: stop at `DISCOVERY_EXHAUSTED_NOT_READY` until Browser or
  transport state changes, or a separately authorized finite official route is
  available. Keep all unsupported claims `UNKNOWN/NOT_READY`; do not infer
  identity, semantics, as-of, coverage, events, license, or source approval.

## Research Reliability Cohort Checkpoint (2026-08-03)

- The deterministic research-only cohort selector was added to the existing
  local NAV screening path. It accepts only explicit
  `unit_nav_unadjusted_research_only`, requires at least 5 years, 1,260 valid
  observations, strict unique/increasing dates, finite positive NAV values, a
  maximum 45-day gap, and a verified CSV/sidecar hash. Any `acc_nav` or
  `adjusted_nav` column is rejected; the selector uses the existing catalog
  quality ordering and does not mutate input rows.
- The read-only local screening run is recorded under
  `D:\tmp\nav_research_screening_20260803\20260803T141000Z`. It scanned
  `2,338` catalog rows and selected `5/50` research-only candidates:
  `003984`, `005660`, `118001`, `161118`, and `006392`. The cohort remains
  `BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`; the threshold was not lowered.
  Screening input hash: `8903e11c56e164d5fd9e08b62902a17da2633d86886321f3ba190c00a833b97a`;
  cohort result hash:
  `f88173c2f89afa519f9b34c71b0934554ba5550e6e903f604450d14140dba917`.
- Strict truth-audit reuse covered exactly those `5` selected codes in
  `D:\tmp\nav_truth_audit_cohort_20260803`. Hash passed for `5/5`, but
  transport, identity, field semantics, as-of, coverage, and license were
  `UNKNOWN` for all five because no suitable authorization/evidence records
  were available. Therefore `ready_count=0`, `accepted_cohort_size=0/50`,
  and no fund entered `READY_FOR_UNIT_NAV_RESEARCH`. Audit input hash:
  `99f266cb864f5b1acb0132d480ec243a50223e9e3d27f6188f88fdfda82bf169`;
  result hash:
  `d1c068824b47d8420d3713a46a78db2989b5d3b6d5f79bb85eb2126dbca7e3fd`.
- The selector and audit outputs remain
  `source_credibility=UNVERIFIED`, `research_only=true`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`. Broad deterministic replay was not run because
  the research-only cohort did not reach `50`; existing synthetic replay and
  canonical-artifact tests remain the appropriate diagnostic evidence. Two
  complete local screening runs with the same input inventory produced the
  same cohort result hash
  `f88173c2f89afa519f9b34c71b0934554ba5550e6e903f604450d14140dba917` and the
  same selected codes; the second run is
  `D:\tmp\nav_research_screening_20260803\20260803T141644Z`.
- Baseline inventory is recorded at
  `D:\tmp\research_reliability_baseline_20260803.json`: `4,664` NAV CSV/sidecar
  inputs, inventory hash
  `2a260c98f3ed8c7178611a2cf886dbd79e9eea43ff3f849eacff6503d880494f`, and
  memory snapshot hash
  `0c60273ee23e2c37e21388e967e27a275e2a756c023a5f0a32686772bec7098d` at
  recording time. Next action is to obtain separately authorized evidence or
  expand the research-only source inventory; do not repair sidecars, fill
  dates, promote fields, unlock a Gate, optimize, shadow, or produce.

## QDII Research-Only History Repair Checkpoint (2026-08-03)

- The bounded QDII history-repair lane now has a finite candidate inventory of
  `527` codes whose recorded names explicitly contain `QDII`. The inventory is
  derived from `data/fund_names.json` and
  `data/historical/funds_universe.csv`; their SHA-256 values are
  `58268a37b82eb755227fa091c1f3df2f4f04705155c60a109089190e53bd25f` and
  `0f7b9b7d63b96ca93fd2777e9bab2c5c7d7448d4ff5aa70367199d05997dc8ae`.
  The canonical inventory hash is
  `f32f92594bb546095336d47010c50297056fcc1a808fbd72e4848add84958aed`.
- Two immutable, sequential transport rounds were used, each capped at `50`
  targets: `D:\tmp\qdii_history_repair_20260803_r01\fetch` and
  `D:\tmp\qdii_history_repair_20260803_r02\fetch`. Their run-manifest hashes
  are
  `3affd9ed592d4826f95044afadc8886744afd9dfec19474d1dbc03f5f2d1bfd3` and
  `78bc1e6f6907be87b7d0316878f63611685e79d89c1e40cdf7f2ee39d0e04b29`; their
  stable evidence hashes are
  `d07e169329c965f9e3309ff72b960475ce86cdf528f550d327e3ea06e6b97d41` and
  `eb4db0254ae904184fa47ac488355b93d1088a72581edc5b85dad255a332ee7c`.
- A no-refetch consolidation was rerun after adding body-file integrity
  checks at `D:\tmp\qdii_history_repair_20260803_verified`. It selected `100`
  round records, staged `92`, retained `8` rejection records, and produced a
  mechanical research-only cohort of exactly `50` funds with
  `cohort_status=READY_FOR_RESEARCH`. The exact ordered `selected_codes`, CSV
  and sidecar hashes are in
  `D:\tmp\qdii_history_repair_20260803_verified\screening\cohort.json`, whose
  cohort result hash is
  `4f27316020d7bcae63bb1243d2a403855a58e0ca13580e472b34815137c70885`.
  Among the selected records, the minimum observation count is `1,682` and
  the shortest history is `7.156889` years; no dates were filled or repaired.
- The staging hash is
  `3511c821e8f9281227a545b5f7ffda09d9aa541370830741a649fc6d21ff4c32`.
  The canonical replay hash is
  `ec54e1b94f25313904b0770c4423f7e248e28dbaba6181b84c0bee3e24c40942`, equal
  to the prior complete replay. The output summary is
  `D:\tmp\qdii_history_repair_20260803_verified\summary.json`.
- Strict truth audit remains `0/50 READY_FOR_UNIT_NAV_RESEARCH`: transport and
  hash are `PASS` for `50/50`, while identity, field semantics, as-of,
  coverage, and license are `UNKNOWN` for `50/50`. Audit result hash:
  `1e5511c90d5cdb609eae8efe8104eb204f76fe39015b07f10ed744a55f4e9a28`.
  Therefore this is only `research-only`, `diagnostic`, and
  `external_research_pending`; it is not approved evidence, credible return,
  alpha, adjusted NAV, or production data.
- The helper and skill now document multi-round consolidation through repeated
  `--reuse-fetch-run` arguments. Reused successful records must point to an
  existing body below the immutable fetch root, and the helper recomputes its
  SHA-256 and byte length before staging. Missing, tampered, path-escaping, or
  duplicate-code inputs fail closed. Focused repair tests passed `9/9`;
  research/catalog/audit/backtest contract tests passed `50/50`; harvester
  parser tests passed `13/13`; and `py_compile` passed.
- No repository data was promoted: `data/**` and `results/**` were not written,
  and no commit or push was performed. The controls remain
  `research_only=true`, `BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`. The next action is separately authorized strict
  source-evidence review; do not unlock, optimize, shadow, or produce.

## QDII Lane Latency Checkpoint (2026-08-04)

- The completed QDII transport rounds did not show an uncontrolled network
  stall: both 50-target rounds closed with bounded retries and retained
  immutable fetch artifacts. The observable slow path was local processing.
- The no-refetch consolidation of the two large fetch rounds took about
  `86.3` seconds wall-clock. The input included a roughly `235 MB`
  `fetch_records.json` and large row-observation artifacts; the time was spent
  in local JSON/observation parsing, body/hash verification, staging, catalog
  screening, and offline truth audit, not endpoint retries.
- A separate full-repository pytest attempt previously timed out after about
  `304` seconds without a usable summary. Focused harvest/parser/contract
  suites passed, so full pytest timeout is a verification-job limitation, not
  evidence that the NAV endpoint is unavailable.
- The `nav-source-harvester` skill and QDII reference now require transport vs
  local-delay classification, phase elapsed times, retained body bytes, parsed
  observation count, a `no_progress` marker, immutable fetch reuse, a maximum
  50-target batch, bounded sequential retries, and focused tests. These are
  observability and throughput safeguards only; they do not change the
  history bar, NAV basis, source semantics, or Gate controls.
- Residual optimization opportunity: if future rounds remain slow, cache or
  stream the large immutable fetch record index so the same JSON is not loaded
  repeatedly. Any such change must preserve raw bodies, hashes, row-level
  provenance, and the existing canonical replay hash; do not optimize by
  dropping observations or weakening audit categories.

## 2026-08-04 End-of-Day Closeout

- 今日收口结论：QDII 临时机械 cohort 为 `50/50`，但严格来源证据 ready 为
  `0/50`。transport/hash 为 `50/50 PASS`；identity、field semantics、as-of、
  coverage、license 均为 `50/50 UNKNOWN`。严格审计结果仍以
  `D:\tmp\qdii_history_repair_20260803_verified\summary.json` 及其
  `strict_truth_audit_result_hash=1e5511c90d5cdb609eae8efe8104eb204f76fe39015b07f10ed744a55f4e9a28`
  为准。
- 明日待办优先级已冻结：先逐只补上述五类来源证据并复用现有 truth-audit；若没有 separately
  authorized 的证据，继续保持 `UNKNOWN/NOT_READY`。证据闭合前不做 source approval、
  adjusted-NAV admission、参数优化、shadow 或生产动作。
- 证据闭合前允许的下一步仅是只读 research-only 诊断：为现有 `D:\tmp` staging 增加显式
  输入适配，随后比较固定策略、因子策略、hold、cash 和 exposure-matched baseline；结果不得
  改称可信收益或 alpha，也不得写入 `data/**` / `results/**`。
- 今日未抓取新数据、未运行回测、未修改 `data/**` / `results/**`，未 commit/push。硬约束继续为
  `research_only=true`、`BACKTEST_CREDIBILITY_BLOCKED`、`gate_unlock=false`、
  `optimization_allowed=false`、`shadow_allowed=false`、`production_allowed=false`。

## Backtest Research-Chain Repair

Implemented in the current uncommitted working tree on `2026-08-03`:

- The monthly engine, factor walk-forward path, and personal lot replay now
  share a research-only result contract with
  `calculation_status=RESEARCH_CONTRACT_VERIFIED`, explicit source-evidence
  status, input-manifest SHA-256, return basis, timing contract, period/daily
  ledgers, and a complete fail-closed Gate snapshot. The product state remains
  `BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.
- Monthly benchmarks now distinguish decision-date candidate-pool
  `equal_weight` from the frozen-universe `all_funds` benchmark. Position
  validation is finite, bounded, and duplicate-safe; missing selected NAV
  stays cash; and costs use full weight turnover for initial buys, rebalances,
  and clearing cycles. `min_nav_days` is passed through `BacktestConfig` and
  the data loader while preserving the legacy date-range factory call.
- Factor CLI and API use one runner. The API keeps the legacy `registry`
  argument without reading historical IC weights; `dynamic` is an `ic` alias
  and is omitted from `--scheme all`; factor CLI defaults do not silently use
  the personal next-available-NAV contract. Generated checker-shaped artifacts
  remain contract-only and all permission flags are false.
- Project skill `quant-strategy` was tightened from this execution's evidence:
  it now requires CLI/API parity, complete turnover/cash ledgers, artifact and
  Gate checks, synthetic fixtures, an approved `D:\\tmp` pytest fallback when
  the default temp ACL is blocked, and an explicit codegraph-service fallback.

Verification evidence for this execution:

- The focused research/backtest boundary passed **310 tests, 11 warnings**,
  including the **8** newly added contract tests.
- Modified Python modules and tests passed `py_compile`; `git diff --check`
  passed with only Git's LF-to-CRLF working-copy warnings.
- A fixture factor artifact passed the existing artifact checker and retained
  `BACKTEST_RESULT_ARTIFACT_CONTRACT_ONLY` permissions. No real-data backtest
  ran, no file was written under `data/` or `results/`, and no source approval,
  adjusted-NAV admission, Gate unlock, production action, commit, or push was
  performed.
- A broader `pytest tests` attempt timed out after about 304 seconds without a
  usable result summary; it is not counted as a pass. The targeted boundary is
  the reproducible acceptance evidence for this change, with full-suite runtime
  as residual environment risk.

Second-stage Gate work remains explicitly deferred: adjusted-NAV semantics and
source approval, historical publication/available-date evidence, QDII
calendar/FX proof, and any optimization, shadow, or production permission.

## Historical Snapshot (superseded by the 2026-08-22 snapshot)

Snapshot time: `2026-08-04` (personal daily buy-amount strategy stage 2
contract remains scheduler accepted and frozen; the stage-3 pure-core freshness
remediation, downstream source cutover, legacy ledger-autowrite cutoff,
docs-only 03d3 confirmed-buy verified-snapshot/confirmation-binding design, 03e
implementation-readiness review, 03f offline evidence-admission design, and
the isolated 04a/04b/04c self-attested personal-log contract, validator, and
local JSON store are scheduler accepted; 04d is independently ACCEPTED as a
design-only handoff to restricted 04e; 04e is implemented and verified, with
independent acceptance **`ACCEPTED`** for the isolated CLI only; the new 05a
personal-research frontend/manual-confirmation contract and 05b review are
independently **`ACCEPTED`** as a design-only handoff; restricted 05c is now
implemented, independently reviewed, and scheduler **`ACCEPTED`** within its
single-file whitelist; the high-assurance confirmed-buy path remains
`REJECTED` / blocked; all nonzero executable suggestions remain blocked;
product Gate surface **unchanged**; not deployed)

- **Research reliability track (user-authorized 2026-07-31, lightweight mode):**
  reproducible research and reliability assessment are now the immediate
  priority; the backtest framework contract is now implemented and usable for
  synthetic or otherwise explicitly admitted research inputs. Parameter
  optimization remains deferred until source evidence, accepted-cohort
  controls, and time-split checks are complete. Local read-only research and
  focused tests are allowed, but this does not authorize trading, Gate changes,
  deployment, or production behavior.
- **Global credibility state:** `BACKTEST_CREDIBILITY_BLOCKED` remains active;
  adjusted-NAV evidence is still incomplete, and no optimization, shadow, or
  production permission follows from the current research track.
- **Active research mainline (user-authorized 2026-07-31):** the mechanism
  audit of the unified monthly engine, factor walk-forward path, and daily DCA
  path is now complete. The framework is usable as a reproducible research
  calculation chain, but further work remains research-only input and source
  reliability work; no optimization result is trusted, and no real-data
  return, alpha, IC, or total-return claim is authorized.

- **Backtest framework availability (implemented and verified 2026-08-03):**
  the monthly engine, factor walk-forward CLI/API, and personal lot replay are
  available for contract-level research runs. They share canonical output,
  input-manifest, timing, return-basis, ledger, and fail-closed Gate fields;
  `calculation_status=RESEARCH_CONTRACT_VERIFIED` is allowed for the
  calculation chain. This does **not** promote the result to credible or
  production-usable research: `backtest_credibility=BACKTEST_CREDIBILITY_BLOCKED`,
  `gate_unlock=false`, `optimization_allowed=false`, `shadow_allowed=false`,
  and `production_allowed=false` remain in force.

- **Latest verification boundary (2026-08-03):** the preceding backtest
  contract/regression boundary reported **310 passed, 11 warnings**; the
  optimizer/import refactor's affected combined suite reported **102 passed,
  3 warnings**. Modified modules passed `py_compile` and `git diff --check`.
  No real-data backtest, parameter search, source approval, or Gate action was
  performed; the full repository suite remains unclaimed.

- **User return-metric clarification (2026-08-02):** for personal research,
  the primary interest is gross unit-NAV price return / observed NAV movement;
  a fee-related return difference of roughly 1–3% is acceptable. Fee evidence
  is therefore secondary sensitivity analysis rather than a blocker for gross
  unit-NAV research. This does not turn gross unit-NAV change into net or total
  return, relax basis/field-semantics/as-of/timing requirements, or change the
  `BACKTEST_CREDIBILITY_BLOCKED`, source-approval, Gate, or production states.

- **Personal short-holding replay contract (implemented and verified 2026-08-02):**
  `core/backtest/personal_research.py` now provides the shared
  `PersonalResearchContract`, explicit `FeeSchedule`, independent lot replay,
  next-observation NAV execution, a 31-calendar-day maximum holding period,
  gross unit-NAV price return, cash-flow-neutral TWR, fee scenarios, and
  fail-closed `net_return_status` values. Missing fee schedules keep gross
  results available but set net return/XIRR/TWR to blocked or unavailable;
  missing sell NAVs are marked `data_insufficient` rather than silently held.
  Unit-NAV input requires explicit basis metadata; `acc_nav`, `adjusted_nav`,
  mixed basis, invalid dates, and invalid NAV values are rejected.

- **Replay/freeze contract (implemented and verified 2026-08-02):**
  `core/backtest/replay.py` and the walk-forward CLI record CSV/sidecar/code
  SHA-256 values, configuration, factor/window settings, fee/timing policy,
  timezone, currency, and date semantics. Manifest changes raise
  `INPUT_MANIFEST_MISMATCH`; canonical results exclude runtime identity and
  absolute-path fields. The daily strategy uses the personal contract only by
  explicit opt-in; walk-forward defaults to a one-month test window; the
  monthly engine remains an explicitly marked auxiliary path.

- **Personal unit-NAV return contract (implemented and verified 2026-08-02):**
  [`docs/personal_research_unit_nav_return_contract.md`](personal_research_unit_nav_return_contract.md)
  fixes the personal primary metric as gross unit-NAV price return under
  `unit_nav_unadjusted_research_only`. It requires next-available/as-of
  labeling, rejects `acc_nav`/`adjusted_nav`/mixed basis, keeps missing-fee
  net/XIRR/TWR outputs blocked or unavailable, and retains
  `external_research_pending`; it does not change the credibility Gate.

- **Fixed control and local replay diagnostic (implemented and verified,
  superseded by the 2026-08-03 contract repair):**
  `scripts/factor_walkforward.py` supports `scheme=fixed` in both the function
  API and CLI. The fixed control equal-weights every valid test-window member
  without factors, training weights, or ranking; complete turnover makes the
  first allocation cost explicit, so its gross benchmark control remains
  equal-weight while net alpha reflects cost and `n_factors=0`.
  `--scheme all` now emits `fixed, equal, ic, icir`; `dynamic` remains an
  explicit `ic` compatibility alias. Synthetic, CLI, and related walk-forward
  checks passed. The read-only local scan accepted **0**
  files into the strict homogeneous unit-NAV/source-metadata cohort out of
  **2,316** rejection records, so the required 50-fund replay is
  `BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`; the threshold was not lowered. The
  two explicit unit-NAV smoke replays are deterministic, but remain
  `SMOKE_ONLY_NOT_ADMITTED` with missing-fee net results blocked. External
  practice research remains `external_research_pending`.

- **Verification boundary (2026-08-02):** the final shared-path suite passed
  **200 tests, 11 warnings**; task modules passed `py_compile`, tracked-file
  `git diff --check`, and the new-file trailing-whitespace check. Read-only
  mechanical smoke replay passed for local `012922` and `021842` unit-NAV CSVs;
  `017641` remains outside the approved personal scope and is not admitted. No `data/**` or
  `results/**` file was written, and no adjusted-NAV approval, optimization,
  Gate unlock, production action, commit, or push occurred.

- **Backtest framework mechanism audit (implemented and verified 2026-08-01):**
  independent synthetic-oracle coverage now checks monthly decision/holding
  timing, empty-month clearing, incremental-position costs and matched
  benchmarks; walk-forward split isolation, future-data perturbation,
  registry isolation, and non-finite return handling; daily DCA cash-flow,
  budget, TWR/total-return, date-order, and fee contracts; and fail-closed NAV
  basis metadata. The focused audit/determinism/contract boundary reported
  **242 passed, 3 warnings**; related `py_compile` and `git diff --check` checks
  also passed. This validates code mechanics and reproducibility only, not the
  credibility of the underlying NAV sources.

- **Canonical result contract (implemented and verified 2026-08-01):**
  `core/backtest/canonical.py` defines stable UTF-8 JSON serialization and
  SHA-256 rules (sorted keys, fixed separators, finite numbers only), and
  `scripts/factor_walkforward.py --stdout-json` emits only the canonical
  result on stdout while keeping logs on stderr and avoiding `results/**`
  writes. `walkforward_results.json`, `walkforward_run_record.json`, and
  `run_manifest.json` carry the canonical result hash; run metadata may vary,
  while the canonical result hash must not. Stream output is not an audit
  artifact, and Python return structures remain backward-compatible.

- **Adjusted-NAV evidence boundary (2026-08-01):** the current narrow
  authorization covers read-only official metadata discovery for `012922` and
  `021842` only. It does not cover `017641`, candidate-packet assembly, source
  approval, Gate unlock, or production use. Any candidate packet remains an
  unapproved discovery artifact until a separately authorized review.

- **Local NAV catalog/screening track (implemented and verified 2026-08-01):**
  `core/nav_research_catalog.py` and
  `scripts/screen_nav_research.py` scan local NAV CSV/sidecar files only and
  produce a deterministic catalog plus a capped advanced-audit queue. The
  scanner keeps `unit_nav_unadjusted_research_only`, legacy `nav`, and
  `acc_nav_research_only` separate; it never promotes `acc_nav` to
  `adjusted_nav`, repairs sidecars, fills calendar gaps, fetches data, or
  changes Gate/production state. Focused tests report **12 passed**.

- **Latest local NAV screening evidence (2026-08-01):** run
  `D:\tmp\nav_research_screening\20260801T121227Z` contains the five
  research-screening outputs. It cataloged **2,338** code rows from **2,332**
  local CSVs, **2,332** sidecars, and **6** local-universe missing-CSV
  diagnostics; **2,316** rows passed a selected local NAV lane, **22** were
  `BLOCKED`, and the queue contains **10** rows. `012922`, `017641`, and
  `021842` are all in the queue. The scan found **0** actual `adjusted_nav`
  columns and **0** proven adjusted-NAV semantics; all rows remain
  `source_credibility_status=UNVERIFIED`, `research_only=true`,
  `backtest_credibility=BACKTEST_CREDIBILITY_BLOCKED`,
  `gate_unlock=false`, and `production_allowed=false`. The run manifest
  recorded **4,667** input hashes; the final read-only hash recheck passed.

- **Latest read-only credibility inventory (2026-08-01):** across the same
  2,338-code union there are **0** proven adjusted-NAV rows, **350**
  `acc_nav_research_only` rows, **1,982** unit-only degraded rows, and **6**
  local-universe rows missing NAV. Optimization, factor mining, shadow, and
  production remain disabled; these counts are diagnostics, not evidence of
  source approval or investable performance.

- **Offline NAV truth audit (implemented and verified 2026-08-02):**
  `core/nav_truth_audit.py` and `scripts/audit_nav_truth.py` now provide a
  read-only, fail-closed audit over a fixed target list, local CSV/sidecar
  bytes, and separately supplied offline evidence records. The report keeps
  `transport / identity / field_semantics / as_of / coverage / hash / license`
  as separate statuses; records the required source fields and official check
  columns; maps `DWJZ -> unit_nav`, `LJJZ -> acc_nav`; rejects unresolved field
  conflicts; and never repairs sidecars, fills dates, or treats an AKShare
  transport success as official semantic proof. Output is restricted away from
  `data/**` and `results/**` and defaults to `D:\tmp`.
  The focused boundary is **48 passed**; `py_compile`, `git diff --check`, and
  the adjusted-NAV packet-validator regression (**4 passed**) also passed. A
  real local two-code run for `012922` and `021842` returned
  `ready=0` / `BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`; no network request,
  packet assembly, source approval, Gate unlock, production action, or repo
  data/result write occurred. The audit tool is verified. By the current scope
  decision below, official evidence is not used for this research run; official
  field, first-visible/revision, and license evidence therefore remain
  `NOT_USED_BY_SCOPE_DECISION` / `UNKNOWN`, not passed or approved.

- **Current source-scope decision (2026-08-02, explicitly confirmed by the
  user):** do not use or continue pursuing official manager/CSRC evidence for
  this narrow research run. The source route is recorded as
  `AKSHARE_AGGREGATOR_RESEARCH_ONLY`: AKShare is the transport/aggregation
  layer for the already-local NAV files, not proof of official identity,
  field semantics, point-in-time visibility, revision policy, or license.
  Existing official metadata notes remain historical gap references only and
  are not treated as current research inputs or source approval. The strict
  labels remain `DWJZ -> unit_nav`, `LJJZ -> acc_nav_research_only`, and no
  `adjusted_nav`; unknown source metadata is not inferred or auto-filled.
  This scope choice does not clear the credibility Gate or authorize
  production, optimization, or a claim that the data is officially verified.

- **Interface-observation evidence standard (user-confirmed 2026-08-02):** for
  the current historical-NAV research lane, do not spend the next round proving
  that a provider's historical values are economically “correct”; the minimum
  question is whether the interface explicitly returned the target fund, date,
  raw field, and value. Mark a row `INTERFACE_EXPLICIT_OBSERVED` only when the
  URL/parameters, HTTP status/final host, retrieval time, field locus, and
  response SHA-256 are retained. A generic shell, error, or response without
  the target row is `INTERFACE_NOT_OBSERVED`/`UNKNOWN`, not a value. This is an
  observation label only: it does not prove historical completeness, no
  revision, as-of visibility, license, official source status, or
  `adjusted_nav`; `unit_nav`, `acc_nav`, and `adjusted_nav` remain separate and
  all Gate/production boundaries remain unchanged.

- **Latest public-interface reauthorization and probe (2026-08-02, current
  execution unit):** the user explicitly re-authorized a read-only probe of
  public AKShare/Eastmoney routes for `012922` and `021842` to clarify field
  meanings and look for an adjusted/total-return lead. This is an exception
  for the public aggregator interface only; it does not reopen official
  manager/CSRC evidence, source approval, packet assembly, Gate unlock,
  production use, credential access, login, or repository `data/**` /
  `results/**` writes.
  - Local `_libs/akshare` is version `1.18.81`. `fund_open_fund_info_em`
    requests `https://fund.eastmoney.com/pingzhongdata/{code}.js` and maps
    `Data_netWorthTrend` to `unit_nav` plus `equityReturn` to the displayed
    daily return; it maps `Data_ACWorthTrend` to `acc_nav`. The adapter drops
    the raw `unitMoney` field, whose upstream comment says `每份派送金`.
  - A read-only HTTP 200 probe on 2026-08-02 returned 1,064 rows for
    `012922` (2022-01-11 through 2026-07-30) and 488 rows for `021842`
    (2024-07-25 through 2026-07-30). The two raw series had equal row/date
    coverage and an observed maximum absolute unit-versus-accumulated
    difference of `0.0`; `unitMoney` was non-empty on `0` rows for both.
    This is an observed sample result, not a completeness or no-event proof.
  - `indicator="累计收益率走势"` calls the Eastmoney
    `pinzhong/LJSYLZS` endpoint with `indexcode=000300` and returns three
    named curves (fund, peer average, and 沪深300), not an adjusted NAV field;
    its observed point counts were `214` and `245`, so it is not a complete
    daily NAV history. `fund_open_fund_info_em`'s `period` argument does not
    limit the unit/accumulated history branches.
  - The two fund detail branches for `分红送配详情` and `拆分详情` returned
    empty frames, `fund_value_estimation_em("QDII")` returned an empty
    frame, and the current all-fund snapshot had blank 2026-07-31 values for
    both targets while showing 2026-07-30 values. These observations do not
    establish publication/visible timestamps or complete event coverage.
  - The only actionable public lead is the raw `unitMoney` distribution
    field, which could be a future transform input if non-empty and proven
    complete. It is empty for both scoped pilots, and no explicit
    `adjusted_nav`, 复权净值, or total-return definition was found in the
    inspected AKShare fund adapter or returned target payloads. Therefore
    this probe did not discover a usable adjusted-NAV route. Keep
    `unit_nav` as `unit_nav_unadjusted_research_only`, `acc_nav` as
    `acc_nav_research_only`, and `adjusted_nav=NOT_ESTABLISHED`.
  - Probe output was stdout-only; no response body, cookie, credential,
    CSV, sidecar, or result artifact was retained. `BACKTEST_CREDIBILITY_BLOCKED`,
    `source_approval=false`, `adjusted_nav_source_approved=false`, and
    `gate_unlock=false` remain unchanged.

- **Project-local Codex skill isolation (implemented and verified 2026-08-02):**
  `adjusted-nav-evidence` now exists only at
  `.agents/skills/adjusted-nav-evidence`; the former global
  `%USERPROFILE%\.codex\skills\adjusted-nav-evidence` directory was removed.
  Codex repository discovery uses `.agents/skills`, so launch Codex from
  the project root; a fresh session is required to refresh cached skill
  metadata. The local copy contains 7 files; `quick_validate.py` and its
  4 regression tests pass. This relocation changed no `data/**`, `results/**`,
  source-approval, Gate, production, commit, or push state.

### 历史当前执行清单（已由顶部 Current TODO 取代，2026-08-04）

以下清单是三组提交和回测可信研究链修复完成后的本地后续事项；后方旧清单和日期段只作历史追溯，若有冲突以上方 Current TODO 为准。

**已收口：** 三组提交已完成并通过逐组 manifest、暂存区边界和相关定向测试；官方路线 r6
已比较并判定 `NO_TRANSPORT_IMPROVEMENT`；QDII 机械 research-only cohort 已达 `50/50`，
但严格 truth-audit `READY_FOR_UNIT_NAV_RESEARCH` 仍为 `0/50`。

**框架层结论：** 月度引擎、因子 walk-forward CLI/API、个人 lot replay 和统一 artifact
contract 已可用于研究计算；框架层不再是当前待办。`calculation_status` 可以为
`RESEARCH_CONTRACT_VERIFIED`，但结果仍必须保持 `BACKTEST_CREDIBILITY_BLOCKED`，不代表来源
可信、投资结论成立或生产可用。新 QDII 50 只仍只存在于 `D:\tmp` research staging，尚未作为
正式 `data/**` 输入，也尚未生成正式策略比较结果。

**官方证据 round23（2026-08-04）：** 从 round22 冻结 homepage 观察中选出
5 条合规 99fund 详情路并完成有界 GET；新增 `001668`、`004419`、`004420`、
`004421`、`004422` 的 target-local identity。round23 组装结果为 identity
`11/50`，但固定 50 只 truth-audit 仍为 `READY_FOR_UNIT_NAV_RESEARCH=0/50`；
JPMorgan homepage timeout 保持为 transport gap，未产生正文。

1. **P0 — 维护 memory / Git 账本边界。** 本次 memory 整理已完成并只留在本地；后续如需
   memory-only commit 必须单独 review 和授权，不自动 push。不要用 `git add -A`，也不要把
   `data/`、`logs/`、结果或临时目录带入后续提交。
2. **P1 — 维持有界 NAV 观察路线。** 只有 browser/transport 状态实际变化后才重试已知官方 URL；每轮先运行
   `compare_rounds.py` 再按 action plan 选择下一动作。保留成功正文的 identity/field-locus/coverage/hash，
   丢弃失败 HTTP、error、WAF 和未授权 host 正文；不登录、不用 Cookie/表单/POST、不绕过 WAF。
3. **P0 — 闭合 50 只 QDII 的严格 truth-audit 证据。** `INTERFACE_EXPLICIT_OBSERVED` 只表示接口明确返回了
   目标、日期、原始字段和值；`DWJZ/unit_nav`、`LJJZ/acc_nav`、`adjusted_nav` 永不混栏或自动 promotion。
   对固定 50 只逐只补齐：
   - `identity`：正式代码、基金名称、份额类别及其来源对应关系；
   - `field_semantics`：明确字段字典或来源说明，证明 `Data_netWorthTrend` 是 unit NAV；
   - `as_of`：历史值的发布/可见时间，不能用今天抓取时间替代；
   - `coverage`：官方声明的历史边界、缺口、事件/份额变化和完整性；
   - `license`：保存、研究使用和再分发权限。
   继续复用 `scripts/audit_nav_truth.py`；没有分别授权或合适证据时保持 `UNKNOWN/NOT_READY`，不得补造记录。
   当前 transport/hash 为 `50/50 PASS`；round23 truth-audit 的 `field_semantics` 为
   `22/50 PASS`，`identity`、`as_of`、`coverage`、`license` 仍为 `50/50 UNKNOWN`，
   因此 ready 仍为 `0/50`。
4. **P1 — 只读 research-only 策略回放。** 机械 cohort 已达 `50/50` 后，下一阶段可以读取现有
   `D:\tmp` staging 做诊断比较，但需先建立显式只读输入适配，不复制进 `data/**`。按冻结窗口和 manifest
   运行 fixed/equal/factor、hold、cash 与 exposure-matched baseline，并分别记录零成本、基础成本、压力成本；
   结果只能标为 `research-only` / `diagnostic` / `external_research_pending`，不能称为可信收益、alpha 或优化结论。
   在严格证据未闭合前，不做参数搜索、shadow 或生产动作。
5. **P2 — 处理环境残留。** 先取得目录 ACL，再清理 `_codex_pytest_tmp/` 等权限阻断的临时残留；在此之前
   不反复删除，也不把残留当作研究输入或结果。

**全程硬约束：** 保持 `research_only=true`、`gate_unlock=false`、`optimization_allowed=false`、
`shadow_allowed=false`、`production_allowed=false` 和 `BACKTEST_CREDIBILITY_BLOCKED`；不做 source
approval、adjusted-NAV admission、Gate unlock、shadow、production 或交易。后续 commit / push 均需
单独、明确的用户授权；本次 memory 整理不自动提交。

### 历史记录与旧待办（非当前执行依据，保留追溯）

以下 1–7 项记录的是 r5c 封包收口前的计划；它们不再作为当前执行依据，保留只是为了追溯当时的授权边界。

1. **P0 — 有界 QDII1 来源 intake（用户授权 2026-08-02，替代更早的“排除官方路线”边界）。**
   允许对冻结的 31 行范围（30 只 pilot + 美元份额冻结 gap `013425`）做只读官方经理/CSRC
   路线检查，并以二级聚合源补齐可复核正文；仍禁止来源批准、adjusted-NAV admission、Gate
   解锁、优化、shadow、生产和交易。官方与聚合源必须分栏，`unit_nav`/`DWJZ` 与
   `acc_nav`/`LJJZ` 不得互相 promotion；浏览器不可用时只允许已知 URL 的无登录 GET。
2. **P1 — 保持 NAV 字段和 sidecar 契约闭合。** 对未完成来源核验的字段继续保留 `UNKNOWN`，不从文件名、
   行业常识或 AkShare 推断；不要自动生成/修复 sidecar。`unit_nav`/legacy `nav` 继续作为
   `unit_nav_unadjusted_research_only`，`acc_nav` 继续作为 `acc_nav_research_only`，只有 sidecar 明确证明
   语义时才允许记录 adjusted-NAV 研究候选，且不等于来源批准。
3. **P1 — 明确 raw 抓取边界。** 审查 `scripts/backfill_raw.py` 的 `data/raw/fund/nav` 是否纳入统一 metadata
   sidecar 合同；若不纳入，记录为 raw 归档边界并禁止与研究 NAV 混用。不要在本项中修改原始数据或回填。
4. **P1 — 做真实输入的只读可靠性回放。** 冻结单一 NAV basis 的输入 manifest，记录 CSV、sidecar、配置和代码
   版本 hash；使用至少 50 只同 basis 基金与多个非重叠窗口，比较 equal-weight、固定规则和 score-selected 控制组，
   对同一输入重复运行比较 canonical hash。2026-08-02 已用真实 CLI 和只读 harness 完成一次诊断：
   `unit_nav_unadjusted_research_only` 的 accepted cohort 为 **0/50**；2,316 条 NAV 记录均未通过 NAV 合同（其中
   2,313 条明确缺失来源元数据字段），因而没有运行 broad controls，也没有把 smoke 结果扩展为研究结论。
   若 basis、来源、覆盖、费用或可复现性不闭合，只记录诊断。
5. **P1 — 先闭合可用时点，费用作为次要分析。** 对含 publication/available 时间的输入做 as-of 复核；主指标使用
   gross unit-NAV price return，缺费用证据时可继续该研究，但必须将 net return/XIRR/TWR 标为 blocked 或 unavailable。
   只有需要净收益/总收益时才补齐可审计的买入费和持有天数赎回费 `FeeSchedule`；允许约 1–3% 的费用差异，但不把 `fee_rate=0` 当真实净收益。
6. **P2 — 清理执行环境残留。** 在取得目录 ACL 后移除工作区未跟踪的 `_codex_pytest_tmp/`；该目录不是研究输入或结果，当前不能因权限限制清理。
7. **P0 — 持续维持边界。** 保持 `research_only=true`、`gate_unlock=false`、
   `production_allowed=false`、`BACKTEST_CREDIBILITY_BLOCKED`；禁止自动交易、生产操作、Gate unlock、提交/推送，
   不修改 `data/**`、legacy `results/**` 或 Pilot 清单。

- **完成项（本次 execution unit）：** 完成框架机制审计和 canonical 输出；新增/补强审计、确定性与临时 fixture 测试，
  相关测试 **242 passed, 3 warnings**，并通过 `py_compile`、`git diff --check`。本地 NAV scanner/CLI 的聚焦测试
  **12 passed**，最终扫描输出已由 run manifest 和输入 hash 复核。未运行真实优化、shadow、生产操作或联网抓取。
- **完成项（本次个人短持有期 execution unit，2026-08-02）：** 完成共享 lot/费用/manifest 合同、日度接入、
  Walk-forward 一月默认和月度辅助标记；新增 basis 缺失、31 天到期、缺卖出点、费用阻断、TWR/XIRR 与 manifest
  篡改测试。最终共享路径为 **200 passed, 11 warnings**；本项仍只证明代码机械性和可复现性，不证明 NAV 来源或投资优势。
- **研究因子 T 桥接性能优化（实现并验证，2026-08-02）：**
  `scripts/research_factor_t_bridge.py` 增加仅限单次 `run_research` 的逐基金 LRU
  `FactorSnapshotCache`，缓存键包含基金、规范化 signal date 和 `min_nav`，容量为
  `train_days + step_days + test_days`；训练 observations、factor T scores 和 momentum
  路径共享规范化 NAV。内部热路径改用严格等价的 `DatetimeIndex.searchsorted` 前缀/未来切片，
  `_factor_stats` 共享数值清洗和日期分组；未修改共享 30 因子公式、Hurst 算法、NAV 口径、时点语义或 Gate。
  `scripts/profile_research_factor_t_bridge.py --benchmark` 新增无 cProfile 的 bounded benchmark，
  固定 5 只基金、最近 1,200 个日期和全部 12 个 bounded folds，输出仅限 `D:\tmp`。
  优化前同机同输入基线为 **500.041459 秒**；优化后三次为 **271.810366 / 235.142383 /
  168.079656 秒**，中位数 **235.142383 秒（基线的 47.02%）**。三次 canonical result hash
  均为 `6ad0926dde1a7bb8f2a8822b426a7b36ce45387a59204828e4ccd3862c9f7309`。
  聚焦桥接/profiler/相关回归为 **46 passed**，`py_compile` 通过；未写入 `data/**` 或 `results/**`。
  这是研究流水线的机械性能优化，不是因子/参数优化，也不构成 alpha、回测可信度或生产许可证据。
  `research_only=true`、`gate_unlock=false`、`optimization_allowed=false`、`shadow_allowed=false`、
  `production_allowed=false` 保持不变；核心来源可信度、广泛同口径 cohort 和多时间切分可靠性问题仍未解决。
- **真实输入只读可靠性回放（诊断并 fail-closed，2026-08-02）：**
  运行 `rtk python D:\tmp\personal_unit_nav_replay_20260802.py`，输出仅写入
  `D:\tmp\personal_unit_nav_replay_20260802`。固定输入 manifest 为
  `5f6015142a86673d26af28b3a7249f924370ccf8e3a4d173507085a7634f49b9`，重复构建 hash 一致；
  `replay_diagnostic.json` 的 `rejection_count=2316`、`accepted_unit_nav_count=0`，状态为
  `BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`。两个 smoke 基金重复回放 hash 均为
  `ee57140eaf36601d8444424da0ca4018ec45ce8e8c8f780ea5d1c1aa118c9f6f`，但不构成 broad 样本证据；
  `equal/fixed/score-selected` 多窗口比较、cohort replay hash 和 alpha 结论均未运行/未产生。
  这是数据合同阻断，不是策略收益为零；没有写入 `data/**` 或 `results/**`，也没有改变 Gate。
- **QDII1 来源补充与批量抓取 skill 更新（实现并验证 2026-08-02）：**
  `D:\tmp\qdii1_nav_sources_20260802_r5c` 的临时包覆盖全部 31 行，保留 24 份官方正文与
  7 份 Eastmoney 二级正文；官方缺口仍为 `007721、017641、018043、019172、019524、019547、019736`，
  状态为 `DISCOVERY_EXHAUSTED_NOT_READY`。二级正文只观察到 `DWJZ/单位净值`、`LJJZ/累计净值`，
  没有 adjusted-NAV 证明；包校验为 34 个 payload、2 个 control、0 个 unmanifested/missing/mismatch，
  Manifest SHA-256 为 `b3be7e64a32c44a771efd9f18e1da86049f0788f5cabae678d221c16771a75af`。
  `.agents/skills/nav-source-harvester` 已强制候选 URL host allowlist、丢弃失败候选正文，并输出
  transport-only scorecard；7 个 skill 回归测试、4 个 packet validator 测试、skill validator 与
  `py_compile` 均通过。没有写入 `data/**` 或 `results/**`，也没有改变 Gate。
- **当前数据底线：** 上述 2,338 行是本机 NAV CSV/sidecar 与可选本地 universe 的并集，不代表全市场，也不代表来源
  可靠性、许可证合规或回测可信度。高级审计、adjusted-NAV 来源批准、Gate unlock 和生产许可均未完成。
- Read this section first. It is the authoritative current state; dated sections
  below are history and may have been superseded.
- **QDII1 intake closure and next-round state (2026-08-02):** the sealed
  temporary package `D:\tmp\qdii1_nav_sources_20260802_r5c` covers all 31 frozen
  rows: 24 retained official bodies and 7 retained Eastmoney secondary bodies.
  The seven official gaps remain `007721`, `017641`, `018043`, `019172`,
  `019524`, `019547`, and `019736`; the non-approving verdict remains
  `DISCOVERY_EXHAUSTED_NOT_READY`. The observed blockers are Tianhong WAF
  challenge shells (`007721`, `018043`), network/transport errors (`017641`,
  `019172`, `019524`, `019736`), and an official 403/404 route failure
  (`019547`). Secondary bodies show only `DWJZ/unit_nav` and
  `LJJZ/acc_nav`; no adjusted-NAV proof was found. No source approval,
  admission, Gate unlock, optimization, shadow, production, or trading follows.
- **QDII1 scope reconciliation (2026-08-02):** the earlier decision to stop
  pursuing manager/CSRC evidence remains in force for the narrow personal
  research lane (`012922`/`021842`). It is superseded only for the separately
  authorized, temp-only 31-row QDII1 discovery lane. Evidence from that lane
  must not be used as an approved research source or silently merged into the
  narrow lane.
- **Harvest skill iteration loop (implemented and verified 2026-08-02):**
  `.agents/skills/nav-source-harvester` now includes the offline
  `compare_rounds.py` comparator and `body_retention.md` rule. Historical r2 to
  r2b comparison produced 18 successful bodies, 4 network errors, and 1 404;
  the WAF repair round classified 2 bodies as `BODY_ROUTE_REJECTED` rather than
  success. The comparator ignores retrieval/retry noise, emits bounded next
  actions, and keeps `research_only=true`, `gate_unlock=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`. Skill tests, packet tests, validator,
  `py_compile`, and `git diff --check` passed. These are transport/process
  improvements only; they do not establish field semantics or as-of coverage.
- **Response-body rule (2026-08-02):** a selected public body is retained when
  it is needed for later identity, field-locus, coverage, or hash review;
  failed HTTP/error/WAF/unapproved-host bodies are discarded. A retained body
  is transport evidence only and never by itself proves adjusted NAV, license,
  or source approval.
- **Scheduler/agent policy (updated 2026-07-30):** the scheduler communicates
  with the user, dispatches bounded execution/review units, decides
  acceptance, and updates this memory. The user requested Luna with high
  reasoning for this candidate-fund work, but the current `spawn_agent` schema
  exposed only `gpt-5.6-terra` and `gpt-5.6-sol`; the bounded, read-only QDII
  inventory therefore used `gpt-5.6-terra` with `xhigh` reasoning. This fact
  must not be represented as Luna evidence or as a model-routing guarantee.
  The prior accepted 05c Luna/max execution and review record remains
  historical evidence for that separate unit only. Future dispatches must use
  the models actually exposed by the current runtime and disclose any variance
  from a user-requested model.
- **Browser runtime recovery / discovery pending (verified 2026-08-03):** the
  invalid `[agents]` block was removed from the global Codex config, and the
  top-level/CCX model was set to the supported `gpt-5.6-terra` after a
  recoverable backup was created at
  `D:\tmp\codex_config_pre_browser_fix_20260803.toml`. Browser runtime setup
  now parses and completes, but `agent.browsers.list()` returns `[]` and the
  requested `iab` backend remains unavailable. The remaining blocker is
  browser-service/backend registration or startup, not the target site or NAV
  data. No Chrome fallback or browser bypass is authorized; until an external
  Codex/browser-service restart makes a backend appear, keep the read-only GET
  fallback and all non-approval/Gate boundaries unchanged.
- **User objective (confirmed):** this project is for the user's own personal
  use, not product promotion, external distribution, automated trading, or an
  institutional-grade data product. The required credibility standard is to
  keep a user who does not understand code or funds from being led into a
  material misunderstanding; it is not to satisfy licensed-terminal or
  production admission standards.
- **Research-candidate lane (user-scoped, `finalized` 2026-07-30):** a
  separate, backend-first, research-only candidate system is implemented and
  verified. `core/research_candidates.py` reads only local artifacts;
  `scripts/research_candidate_scan.py` writes dated research snapshots and
  structured run logs; `config/us_qdii_candidate_pool.csv` holds a manually
  maintainable fixed US-QDII pool; and the read-only API/frontend shows
  candidates, purchase state, daily purchase limit, and data-quality issues.
  The scanner has no LLM, network, browser, broker, order, or trading path.
  Policy/dividend candidates use deterministic name and local-holdings sector
  mapping; US-QDII candidates are selected only from the active fixed pool.
  Every output has `candidate_amount="0"`, `execution_allowed=false`,
  `automatic_order_allowed=false`, and `gate_unlock=false`. This lane does not
  connect to 05c adoption, personal records, daily buy amount, ledger,
  database, confirmed-buy, or any financial Gate.
- **Candidate data-quality state (as of the verified local scan on
  2026-03-31):** the snapshot produced 1 policy candidate and 30 fixed-pool
  US-QDII candidates with `status="degraded"`; all 31 are non-adoptable because
  no local purchase-status/limit CSV was supplied. The scan also reported that
  558 dividend funds lack a usable deterministic name-or-holdings sector
  mapping. These are explicit standardized logs, not fabricated repairs. Run
  summaries and JSONL events carry `run_id`, `timestamp`, `stage`, `severity`,
  `code`, `message`, and `recoverable`; relevant codes include
  `SOURCE_MISSING`, `FETCH_FAILED`, `PARSE_FAILED`, `STALE_DATA`,
  `FUND_MAPPING_MISSING`, `PURCHASE_STATUS_UNKNOWN`, and
  `PURCHASE_PAUSED`.
- **Candidate next data step (workflow frozen, implementation not yet started):**
  do not build a full-market or daily automatic purchase-status collector. The
  approved direction is a human-pointed, Agent-assisted task flow for the fixed
  US-QDII pool: a task names the fund code, missing fields, target purchase
  channel, and a bounded search budget; AkShare is used only as a lead; the
  Agent searches official fund or actual-channel evidence; a human reviews and
  adopts the result; only an adopted, fresh local projection may be passed to
  `scripts/research_candidate_scan.py --purchase-status-csv`. Unknown, stale,
  conflicting, channel-ambiguous, or unreviewed facts remain non-adoptable.
  The workflow must freeze a temp evidence packet with source locators, raw
  values, normalized status, observation time, gap notes, and hashes. Daily
  amount calculation remains outside this lane and requires a separately scoped
  recheck/cap integration before it may consume those limits.
- **Purchase-interface probe (2026-07-30, read-only):** `ak.fund_purchase_em()`
  returned 27,087 rows and exposed `基金代码`, `基金简称`, `申购状态`, `赎回状态`,
  `下一开放日`, `购买起点`, `日累计限定金额`, `手续费`, and
  `最新净值/万份收益-报告时间`. For `012922`, the observed values were
  `暂停申购`, limit `10`, minimum `10`; for `021842`, `限大额`, limit `100`,
  minimum `10`; both report time values were the partial string `07-29`.
  The probe also found no matches for these two funds in the existing Jisilu
  QDII interfaces or Eastmoney QDII value-estimation interface. These are
  interface observations and search leads, not approved channel evidence; the
  partial date must not be promoted to a full `purchase_as_of` date.
- **Frozen task-flow rules:** use fund code as the identity key and verify
  formal name/share class; normalize status to `OPEN | LIMITED | PAUSED |
  UNKNOWN | CONFLICT`; a pause overrides any numeric limit; a limit is
  adoptable only when its currency, daily/per-transaction basis, and target
  channel are explicit; default freshness is 72 hours from `observed_at`;
  stop after at most two source classes or 15 minutes per fund and emit
  `UNKNOWN` plus a gap note when the evidence does not close. AkShare rows are
  `AGGREGATOR_LEAD` until human adoption. No task-flow output may alter
  `candidate_amount`, enable execution, or unlock a Gate.
- **Active mainline:** `personal_research_frontend_manual_confirmation`,
  currently **`05c_ACCEPTED_ISOLATED_IMPLEMENTATION`**.
  The accepted contract permits a personal-research flow that displays
  immutable research candidate
  snapshots, separates research-plan adoption from an actual-buy statement,
  and records only a user's post-purchase `USER_SELF_ATTESTED` statement through
  the existing 04b/04c boundary. A nonzero `candidate_amount` is research-only;
  `execution_allowed=false`, `automatic_order_allowed=false`, and
  `gate_unlock=false` remain mandatory. The accepted 05c implementation is
  limited to `strategies/personal_research_frontend_manual_confirmation.py`;
  it creates no personal record and has no UI, scheduler, recommendation,
  ledger, database, network, or confirmed-buy integration.
- **05a/05b acceptance state (authoritative):** the docs-only 05a contract and
  05b independent review are scheduler **`ACCEPTED`**. First-version manual
  records are limited to the existing eight 04b `INPUT_FIELDS`; NAV/price,
  `nav_or_price`, `shares`, and transaction-quantity fields are excluded.
  `share_class` remains a research-snapshot fund-class label, not a transaction
  quantity or 04b record field. The user separately authorized 05c on
  2026-07-29 with the sole implementation whitelist
  `strategies/personal_research_frontend_manual_confirmation.py`; broader file
  scope and any 04b/04c schema extension remain unauthorized.
- **05c acceptance state (authoritative):** the restricted implementation is
  scheduler **`ACCEPTED`** after a Luna/max executor reached `finalized` and an
  independent Luna/max reviewer returned `findings=none` / **`ACCEPT`**. The
  implementation adds immutable snapshot normalization, adoption state
  handling, and the existing 04b/04c adapter within the single allowed file.
  Focused evidence reported `91 passed, 1 skipped`; date, adoption, replay,
  record-conflict, concurrency, freeze, path-failure, write-failure, import,
  compilation, and forbidden-connection checks passed. One host symlink test
  was skipped. A dedicated 05c test file was not created because it was outside
  the explicit whitelist; the independent reviewer recorded that coverage gap
  as an accepted residual risk for this unit.
- **Prior day-end pause:** **`PAUSED_BY_USER_2026-07-25`** is superseded by
  **`RESUMED_BY_USER_2026-07-29_FOR_RESTRICTED_05C`**. The resume does not
  authorize a non-Luna agent, broader files, real personal-record writes,
  commit, push, Gate, deployment, production, or financial execution. With the
  restricted 05c unit accepted, no further implementation or integration is
  authorized without a new explicit scope.
- **Existing runtime boundary:** `04e_ACCEPTED_isolated_cli_only` remains the
  only implemented adapter.
  The accepted 04b pure validator and 04c explicit-path local JSON store provide
  only personal user-attestation and local logical consistency. They remain
  isolated from UI, scheduler, recommendation, ledger, database, Gate, and
  confirmed-buy surfaces; the separately scoped 04e adapter is the only CLI
  boundary. The separate
  high-assurance `personal_daily_strategy_manual_buy_amount` path remains
  **`blocked_after_accepted_stage_3_confirmed_buy_evidence_admission_design_03f`**
  because no real offline authority, confirmation, and canonical-registry
  evidence packet exists. The bounded `03b1` source cutover, `03c1`
  legacy-autowrite cutoff, docs-only `03d3` design, docs-only `03e` readiness
  audit, docs-only `03f` evidence admission design, and isolated `04a`/`04b`/`04c`
  self-attested-log units are accepted.
  Unaccepted `03d1` and `03d2` remain historical design inputs only; accepted
  `03d3` replaces their affected cash-pool
  semantics with verifier-first canonical snapshot identity and a distinct
  trusted confirmation artifact. Accepted `03e` verifies that implementation
  remains `REJECTED`: the three verifiers/registry, their evidence, the schema,
  writer, and concurrency fixtures are absent. Accepted `03f` fixes the future
  offline packet-admission and trust-root contract only; it does not admit real
  evidence. Accepted `04a` defines a separate, personal-only
  `USER_SELF_ATTESTED` record namespace with logical-consistency semantics.
  Accepted 04b/04c implement only that isolated local personal-log behavior;
  they neither change the high-assurance verdict nor authorize integration,
  migration, stage-4 evidence collection, or any Gate change. The restricted
  04e CLI now adapts those public APIs only for explicit user-supplied local
  self-attested JSON writes; it has no production caller, UI, scheduler,
  recommendation, ledger, database, or confirmed-buy connection.
  The independently accepted 04d design froze the CLI, output, path,
  optional-field presence, reason-code, and exit-code contracts. The separately
  scoped restricted 04e CLI implementation is independently accepted within
  its isolated scope. `implementation_allowed_now=true_for_04e_only_under_recorded_conditional_authorization`;
  no broader integration is authorized.
- **04e acceptance state (authoritative):** 04d is independently **`ACCEPTED`**;
  04e is independently **`ACCEPTED`** as the restricted, isolated CLI only;
  the three recorded findings are closed. This acceptance does not authorize
  real personal-record writes or any new feature expansion.
- **04f design status (authoritative):** the docs-only read-only-viewer design
  attempt was **`ABORTED_BY_USER`** before any artifact was created. No 04f
  implementation, store read, test, data/results write, or broader feature
  authorization exists. Today's execution stops here; a future 04f start
  requires a new explicit authorization.
- **04e boundary (unchanged):** the CLI has no production caller and accepts
  only a user-explicit local self-attested JSON path. The self-attested record
  is not external transaction evidence. This acceptance covers only the
  isolated CLI: it does not authorize real personal-record writes, UI,
  scheduler, `list`/`edit`/`delete`, import, migration, or any connection to
  recommendation, ledger, database, or confirmed-buy surfaces.
- **Personal-log authorization state:** the user's conditional authorization for
  the restricted 04e CLI is now satisfied by the independent 04d `ACCEPTED`
  result and was used only for the restricted 04e implementation. The
  authorization remains limited to the isolated CLI and is not confirmed-buy,
  Gate, nonzero-recommendation, or financial-execution authorization.
- **High-assurance confirmed-buy path:** separately
  **`blocked_after_accepted_stage_3_confirmed_buy_evidence_admission_design_03f`**.
  It still requires real verifier, registry, authority, and confirmation
  evidence before any future implementation review. It is not the personal-log
  mainline and has no unconditional `Next mainline` handoff.
- **Global financial state (unchanged):** `code_ready=false`;
  `nonzero_daily_amount_allowed=false`; recommended amounts for `012922` and
  `021842` remain `0`; \u5141\u8bb8\u4eba\u5de5\u6267\u884c=\u5426;
  confirmed-buy writes remain `0`; Gate state is unchanged; nothing is
  deployed; and no real personal record has been written.
- **Anti-misleading requirements:** disclose data basis, timing, staleness,
  missing behavior, and comparison risk in plain language; do not present a
  score as authority.
- **Licensed adjusted-NAV route:** `deferred_not_required_for_personal_use`.
  iFinD / Choice / Wind application and field-dictionary acquisition are no
  longer prerequisites for the personal-use mainline. They remain an optional
  future upgrade if the user later requests institution-grade source semantics,
  productization, broader distribution, or Gate reconsideration.
- **Permanent field discipline:** `acc_nav` must remain labelled
  `acc_nav_research_only`; it must never be renamed, implied, or presented as
  `adjusted_nav`. The unresolved adjusted-NAV evidence gap remains documented
  even though it no longer blocks the narrowed personal-use objective.
- **Credibility Gate status (unchanged):** `BACKTEST_CREDIBILITY_BLOCKED`;
  `adjusted_nav_complete_count=0`, `gate_unlock=false`, and factor mining,
  optimization, shadow, and production remain false.
- **Personal daily strategy stage 1 (scheduler accepted):** the read-only local
  data inventory for fixed funds `012922` and `021842` is accepted with verdict
  **`DAILY_STRATEGY_DATA_INCOMPLETE`**. The inventory is sufficient to locate
  current consumers and P0/P1/P2 gaps, but the available inputs are not yet
  sufficient for a fail-closed daily buy-amount workflow.
- **Stage-2 decision-sheet unit (scheduler accepted):**
  `docs/personal_daily_strategy_contract_decision_sheet_02a.md` is accepted as a
  complete question/contract-input inventory with SHA-256
  `81a8bed769768cffd822f76d92a211041439668ad899ca769ccfe47bbdf4f3e4`.
  It contains 13 decision IDs, preserves observed values as non-decisions,
  separates pre-confirmation eligibility from user confirmation, records
  channel-rule evidence requirements, and classifies actual cash plus current
  dividend/corporate-action semantics as execution-critical.
- **Stage 2 status (scheduler accepted and frozen):** all 13 user decisions were
  collected and normalized; the gap-resolution unit fixed strict freshness
  option `08=A`, disabled automatic score-pause behavior with `11=11-A`, and
  confirmed the minimum fields and two-layer gate with `13=confirmed`.
  `docs/personal_daily_strategy_contract_frozen_candidate_02d.md` is the
  accepted frozen contract with SHA-256
  `3670a10268075ad128245c39aee2ac3913474936c4eafc6abf00867826254ae3`.
  Scheduler state is `contract_frozen=true`, `accepted=true`, and
  `contract_ready=true`.
- **Frozen contract execution state:** `code_ready=false` and
  `nonzero_daily_amount_allowed=false`. `PENDING_STAGE_4_EVIDENCE` and known
  `IMPLEMENTATION_GAP` items remain separate blockers. Until both the contract
  implementation and required evidence pass later review, both funds must emit
  `建议买入金额_元=0` and `允许人工执行=否`.
- **Stage-3 pure-core freshness remediation (scheduler accepted):**
  `strategies/personal_daily_contract.py` and
  `tests/test_personal_daily_contract.py` remain untracked pure-core files.
  The scheduler independently observed `76 passed`, compile success, standard
  library-only imports, and five fail-closed probes, including both prior
  365-day freshness failures. This accepts the bounded pure-core remediation
  only; it does not set `code_ready=true` or authorize a nonzero amount.
- **Stage-3 downstream source cutover (scheduler accepted):** bounded unit
  `personal_daily_strategy_stage3_downstream_contract_source_fix_03b1` removes
  `detail_file`, `latest_file`, and `*_latest_recommendation.csv` action-source
  fallbacks from `portfolio.py` and `api/server.py`. A downstream projection
  now requires an explicit `contract_file` or
  `*_{fund_code}_contract_recommendation.csv` plus a complete contract row with
  literal-boolean `contract_ready is True`; missing, false, string, and numeric
  variants fail closed. Current file-based outputs remain unavailable/zero/
  non-executable because no authorized typed contract writer exists. A fully
  populated legacy latest row is unavailable/zero/non-executable in both the
  API and portfolio aggregation paths.
- **Stage-3 legacy ledger-autowrite cutoff (scheduler accepted):** bounded unit
  `personal_daily_strategy_stage3_legacy_ledger_autowrite_cutoff_03c1` removes
  the two wrapper post-success `record-dca` calls and makes the legacy CSV
  path fail closed. `record_dca_from_csv()` now raises before CSV/ledger work;
  every valid direct `record-dca` CLI arrangement is parsed and rejected with
  exit `2` before project-module import, DB initialization, migration, or
  ledger write. The old automatic CSV path cannot become a confirmation event.
  This does not create a new confirmed-buy writer, alter existing explicit
  `--execute` or dashboard paths, set `code_ready=true`, or authorize a
  nonzero amount.
- **Stage-3 confirmed-buy write-path design (scheduler accepted, docs only):**
  untracked
  `docs/personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d3_verified_snapshot_confirmation_binding.md`
  is the accepted future design overlay for the prior `03d1`/`03d2` cash-pool
  defects. It separates immutable authority-snapshot facts from a signed,
  event-bound one-time confirmation artifact; canonicalizes authority aliases
  and snapshot references fail closed; verifies both evidence domains before
  consumption classification; and defines atomic schema, replay, and fixture
  requirements. Its non-conflicting 03d1 requirements remain cumulative.
  This acceptance is design-only: no confirmed-buy writer, database migration,
  ledger write, Gate change, or nonzero amount is authorized.
- **Stage-3 implementation-readiness review (scheduler accepted, verdict
  `REJECTED`):** untracked
  `docs/personal_daily_strategy_stage3_confirmed_buy_implementation_readiness_review_03e.md`
  independently maps the missing authority snapshot verifier, confirmation
  artifact verifier, canonical alias registry, registry/evidence material,
  journals, typed writer, migration, and concurrency fixture suite to the
  current code boundaries. It confirms that 03d3 is a future design, not an
  implementation. This acceptance does not make implementation ready, set
  `code_ready=true`, permit a nonzero amount, or authorize a build unit.
- **Stage-3 offline evidence-admission design (scheduler accepted, docs only):**
  untracked
  `docs/personal_daily_strategy_stage3_confirmed_buy_evidence_admission_design_03f.md`
  has SHA-256
  `d0639eea71f78eb230ffba66a310899cc84694c198a8e3ea3f08f1d3e80a6db6`.
  It defines only the future offline admission format for authority snapshots,
  one-time confirmation artifacts, and effective-dated canonical alias/snapshot
  mappings: immutable manifests, pinned trust roots, local hash/proof replay,
  validity/revocation, exactly-one mapping, and rejection rules. It admits no
  real packet and does not alter the 03e `REJECTED` readiness verdict,
  `code_ready=false`, `nonzero_daily_amount_allowed=false`, zero real
  confirmed-buy writes, or any Gate. The next meaningful work requires an
  explicitly authorized, bounded offline evidence-packet preflight; it must not
  collect evidence, implement verifiers, migrate schema, or write trades unless
  separately authorized.
- **Self-attested personal-log contract (scheduler accepted, docs only):**
  untracked
  `docs/personal_daily_strategy_self_attested_personal_log_contract_04a.md`
  has SHA-256
  `14e18a78cff676b662090020e3bcf4472fec64002553ab3b7cd84389ce1d9e9e`.
  It creates no runtime record, but fixes the future personal-only namespace,
  explicit-user-input boundary, statuses `SELF_ATTESTED`,
  `CONSISTENCY_CHECKED`, `REJECTED`, and `ALREADY_RECORDED`, exact optional
  balance arithmetic, local replay semantics, and non-authoritative hash-chain
  boundary. It forbids every upgrade, adapter, migration, or evidence exchange
  with the high-assurance confirmed-buy path. It cannot alter recommendations,
  cash Gates, `code_ready`, `nonzero_daily_amount_allowed`, or any confirmed-buy
  write. A separately authorized future implementation may provide only this
  isolated personal-log behavior; it must preserve all current fail-closed
  financial states.
- **Self-attested personal-log validator and store (scheduler accepted):**
  untracked `strategies/self_attested_personal_log.py` and
  `strategies/self_attested_personal_log_store.py`, with their focused tests,
  implement only the 04a personal namespace. 04b is pure in-memory validation;
  04c uses an explicitly supplied existing-parent JSON path, rejects symlinks
  and malformed/corrupt envelopes, revalidates every stored record through
  04b, detects event and receipt conflicts, and uses a directory lock plus
  fsynced temporary-file replacement for append. Exact replay is byte-stable.
  Neither module imports nor calls legacy ledger, database, recommendation,
  daily-strategy, confirmed-buy, or Gate surfaces. The local file is personal
  user-attestation storage only and remains non-authoritative.
- **04d second repaired design (independently accepted, design only):**
  untracked
  `docs/personal_daily_strategy_self_attested_personal_log_design_04d.md` is
  docs-only and freezes the future append command, closed input parser,
  optional-field key presence, persisted JSON envelope distinction, compact JSON
  output, fixed Chinese messages, Windows path preflight, source-accurate
  reason mapping, exit codes, exact help bytes, and the complete D04 matrix.
  It reuses the accepted 04b/04c APIs and defers a read-only viewer. The current
  unit permits only the separately scoped restricted 04e unit.
- **04e restricted CLI (implemented, verified, independently ACCEPTED within
  isolated scope):**
  `strategies/self_attested_personal_log_cli.py` and
  `tests/test_self_attested_personal_log_cli.py` are the only new code/test
  files. The CLI exposes only `python -m strategies.self_attested_personal_log_cli
  append [OPTIONS]`, requires an explicit Windows local-drive store path and
  explicit event fields, uses the 04c public append API exactly once, preserves
  optional mapping presence, emits the fixed 04d JSON/help protocols, and
  fails closed for parser, path, submission, integrity, conflict, lock, and
  write errors. It writes only the user-explicit local self-attested JSON store;
  it has no production caller and does not write real personal records.
  CLI SHA-256:
  `13929981759D92EC2F27B58580593C71E8E6F75435318EBCD2F9A11F4892C10D`.
  Test SHA-256:
  `D4EE3477107682276689A1072D20B6E851F8CC348DDE3B76FD2C07EA36663466`.
  Focused command:
  `python -B -m pytest -q tests\test_self_attested_personal_log_cli.py --basetemp D:\tmp\codex_04e_cli_focused_20260723_4 -p no:cacheprovider`
  -> exit `0`, `86 passed, 1 skipped`.
  Combined command:
  `python -B -m pytest -q tests\test_self_attested_personal_log.py tests\test_self_attested_personal_log_store.py tests\test_self_attested_personal_log_cli.py --basetemp D:\tmp\codex_04e_cli_combined_20260723_2 -p no:cacheprovider`
  -> exit `0`, `177 passed, 2 skipped`.
  Real subprocess checks passed for all four help invocations, exact
  615-byte/25-LF help output, append, replay, stdin rejection, corrupt JSON,
  missing parent, existing lock, both conflict reasons with exit `3`, and
  byte-identical repeated parser rejection. Compilation, import isolation,
  dependency/financial-surface scan, UTF-8/LF/trailing-whitespace checks,
  HELP_TEXT exact comparison with 04d, target diff checks, and temp-artifact
  checks passed. The added scenarios passed `11 passed, 76 deselected`;
  `py_compile`, all 8 state combinations, all four frozen JSON byte checks,
  both damaged-store subprocess cases, and the isolation/boundary checks also
  passed. The CLI and 04c Windows symlink fixtures were skipped because host
  symlink creation is permission-dependent; this remains a host-level residual
  risk. 04e is independently accepted only within this isolated CLI scope; no
  broader integration is authorized.
- **Stage-1 blocking facts:** the tracked pilot NAV is unit NAV plus
  `acc_nav_research_only`, not approved adjusted NAV; dividend events and a real
  QDII valuation/publication/visibility/confirmation calendar are absent;
  purchase constraints are only a stale snapshot; `fee_rate` can remain zero;
  shares are calculated from same-day NAV; missing factors can silently degrade
  to neutral values; `cash_budget` is a one-run total rather than a replenishing
  budget; and `daily_strategy.py` still couples daily sizing to historical
  backtest computation and `results/**` writes.
- **Personal daily strategy boundary (confirmed):** fixed funds only; first
  version outputs buy amounts for manual confirmation. No selling, rebalancing,
  T-trading, automatic orders, parameter optimization, Gate change, deployment,
  or production action is authorized.
- **Official public source discovery (confirmed, scheduler accepted):** execution
  accepted with discovery verdict **`CREDENTIAL_OR_LICENSE_REQUIRED`**.
  Qualifier: this means **only the free public routes reviewed in this round did
  not close `adjusted_nav`**; it does **not** mean every free official route in
  existence is exhausted. Sealed packet remains outside the repo at
  `D:\tmp\adjusted_nav_source_discovery_20260717` (not copied into the worktree).
- **Discovery packet seal (accepted):** `payload=47`, `control=2`, `total=49`,
  `unmanifested=0`, `missing=0`, `mismatches=0`; `MANIFEST.json` SHA-256
  `9b419f3603c1da53cd9fe8dcfcb1ce9e2040ad55acc71f2ad4ae31d7f73d36db` (validator
  exit 0). Covers 9 codes: pilot `012922`,`021842`; parent `006373`; frozen gaps
  `026207`,`026247`,`026292`,`026439`,`026647`,`026704`.
- **What official public materials proved:** manager/CSRC-path public pages/APIs
  establish identity and **unit_nav / acc_nav-style labels only**. They do **not**
  prove `adjusted_nav` / 复权 / total-return semantics. `acc_nav` is not
  `adjusted_nav`.
- **Still UNKNOWN / blocking for source approval:** Wind / Choice / iFinD
  `adjusted_nav` field existence remains **UNKNOWN** without login-export of a
  field dictionary; `license/terms` for research storage/redistribution unproven;
  point-in-time `visible_datetime` not established; revision policy unproven; QDII
  FX basis for an adjusted series unproven; adjusted coverage for the eight target
  codes remains 0.
- **Adjusted-NAV evidence inventory (product surface, unchanged):**
  `adjusted_nav=0`; `acc_nav=3`; `unit-only=1977`; frozen-universe gaps remain
  relative to prior inventory wording unless later remeasured.
- **Personal-use anti-misleading report (scheduler accepted):** the fixed
  baseline now offers opt-in `--personal-report`, a deterministic Chinese
  stdout-only explanation for a novice user. It exposes `acc_nav_research_only`
  basis, declared coverage, missing months, actual score-window lengths and
  504-point truncation, the `STRUCTURAL_COMPARABILITY_RISK` state, plain-language
  metric definitions, and the conclusion that existing evidence is insufficient
  to decide directly which fund is better. Default text and `--json` contracts
  remain unchanged; no personal-report fields were added to JSON.
- **Target-user wording revision (scheduler accepted):** the first comprehension
  review found that the relationship between `adjusted_nav` and paid terminal
  access was still ambiguous, and that unequal windows and automatic-action
  limits needed more explicit wording. The report now states that `adjusted_nav`
  is an adjusted-NAV data basis rather than membership itself, while the currently
  identified verifiable access paths may require licensed-terminal permission;
  because the personal-use path will not open that permission, this report uses
  `acc_nav_research_only`. It also says that `504 vs 125` means unequal scoring
  histories rather than automatically proving missing intermediate months, and
  that neither this report nor another script authorizes automatic buy, sell,
  rebalance, or T-trading actions.
- **Accepted verification:** focused suite **41 passed**; two default JSON runs
  were byte-identical at **25,699 bytes** (SHA-256
  `0947fb875b6ffc33402676fb435656aa73d4130f75e31ae48c460e97ab244210`);
  two revised personal-report runs were byte-identical at **3,289 bytes**
  (SHA-256
  `9ee40cfe47f691d90b39be67f6432d46030ec318e1e74b460eea259c672ad5b3`).
  `data/**` and `results/**` retained the same 33,529-entry metadata fingerprint
  before and after acceptance checks.
- **High-assurance confirmed-buy next entry:** remains blocked pending explicit
  user authorization and actual
  verifier/registry evidence. A future writer/migration/test implementation
  requires a separately scoped authority source, confirmation issuer/proof
  scheme, canonical alias/snapshot registry, pinned evidence, and financial-Gate
  authorization. It must not make the current source cutover or legacy CSV path
  executable, or start stage-4 evidence collection or daily execution
  implicitly.
- **Stop condition:** do not modify the frozen contract, create a contract
  writer, begin broader Stage-3 integration, collect stage-4 evidence, fetch
  data, run backtests/optimization, observe forward signals, or run daily
  execution until a future explicit request.
- **Vendor Access Path Discovery (confirmed, scheduler accepted):** the
  read-only discovery package at
  `D:\tmp\vendor_access_path_discovery_20260717_final` is accepted with
  `MANIFEST.json` SHA-256
  `19aa9e6ff6702879c224e71421f58d31a9f09e2e325c435586e619835b310eea`.
  iFinD's enterprise-user free 3-day trial remains the preferred human entry;
  it still requires a human application, SMS verification, and manual review.
  Acceptance does not mean the trial will be approved or include the target
  fields, and does not approve a source, unlock a Gate, or authorize production.
- **Vendor-access flags (confirmed for this review):** all three have a public
  application/demo entry, so `NO_PUBLIC_ACCESS_PATH.application_entry=false`;
  none has a public no-login field-dictionary/data path, so
  `NO_PUBLIC_ACCESS_PATH.direct_dictionary_or_data=true`; all three require a
  human application, login/认证, or manual review before the candidate access
  can be used, so `HUMAN_APPLICATION_REQUIRED=true`. Public pages did not prove
  a unit-proof upload requirement; keep `unit_proof_requirement=UNKNOWN`.
- **Tooling note (process only):** personal Codex skill `$adjusted-nav-evidence`
  and its stdlib `validate_packet.py` are installed and validator-accepted for
  sealed discovery packets. This is a **workflow tool only** — not source
  evidence, not source approval, and not a Gate basis.
- **Historical Git sync baseline (superseded by the Latest Working-Tree
  Checkpoint above):**
   - At acceptance: `HEAD = origin/master =
     13f0678d25b075a665152c33373130ee660659ad`.
   - This was the then-current committed tip. Subsequent local commits and the
     current ahead-3 / not-pushed state are recorded at the top of this file;
     read Git for any later live status.
  - Adjusted-NAV degraded research baseline most recent related **product code**
    tip: `7b890e1` (ordinary fast-forward range `2445c5a..7b890e1` closed the
    gate_unlock fail-closed fix chain). `7b890e1` is **not** current
    `origin/master`. Non-claims retained for that baseline tip: not deployed; not
    Gate unlock; not production; not real credible backtest authorization.
  - accepted/pushed ≠ deploy / Gate unlock / production / real credible backtest.
- Checker / credibility (**unchanged product gate surface**; still blocked):
  - `status=RESEARCH_BACKTEST_ELIGIBLE`
  - `eligible_for_research_backtest=true`
  - `eligible_for_production_backtest=false`
  - `gate_status=BACKTEST_CREDIBILITY_BLOCKED`
  - `adjusted_nav_complete_count=0`
  - `acc_nav_complete_count=3`
  - `factor_mining_allowed=false`
  - `optimization_allowed=false`
  - `shadow_allowed=false`
  - `production_allowed=false`
  - `gate_unlock=false`
- **Degraded research baseline (accepted+pushed at `c8f87fe`; not deployed):**
  - runner: `scripts/research_acc_nav_selection_baseline.py`
  - tests: `tests/test_research_acc_nav_selection_baseline.py`
  - fixed pilot funds default: `012922,021842` (in-universe)
  - `017641` is out-of-universe control and enters only via explicit
    `--include-control`; never default; no open `--funds` surface
  - fixed params: `start=2025-01-01`, `final_decision_month=2026-05`,
    `top_k=1`, `cost_bps=20`, monthly rebalance, existing quality-score formula
  - return basis: **only** manifest-marked `return_basis=acc_nav_research_only`
  - fail-closed: missing/illegal manifest, `has_acc_nav!=true`,
    `research_only!=true`, `production_allowed!=false`, incomplete/non-positive/
    non-finite `acc_nav`, or unit-nav-only input → refuse (no unit_nav fallback)
  - synthetic visibility lag: **2 business days** on score cutoff;
    `real_first_visible_datetime_established=false`
  - execution model: monthly return **proxy** only; no share/cash ledger;
    `acc_nav` is **not** an executable fill price
  - I/O: default **stdout-only**; does not create dirs; does not write
    `data/**` or `results/**`
  - no `--optimize` / grid / random-trials / production switches
  - CLI fixed surface only: `--include-control`, `--manifest`, `--json`,
    `--personal-report`; the two output-mode flags are mutually exclusive
  - each month requires finite scores+returns for all scoped funds else skip
  - manifest declared path + sha256 binding; no basename/file fallback
  - eligibility Gate/permissions must match exactly; no field overwrite
  - `gate_unlock` required as exact boolean `False` on the verified eligibility
    mapping; missing / `True` / string `"false"` / `0` all fail closed
  - non-claims: no production backtest; no shadow; no mining; no optimization;
    no Gate unlock from degraded `acc_nav_research_only` diagnostics
- **Fixed baseline reproducibility and score-window comparability (current):** the
  fixed `acc_nav_research_only` baseline remains mechanically reproducible, but
  its score cross-section has **`STRUCTURAL_COMPARABILITY_RISK`**. Across all
  16 effective months, `012922` uses a rolling 504-point window, while `021842`
  uses its expanding since-inception history of 125..425 points.
- **Scoring-window metadata contract (scheduler accepted):** each effective
  monthly row now exposes `score_observation_counts`,
  `score_window_start_dates`, `score_window_end_dates`, and
  `score_window_truncated_at_504`, derived from the actual cutoff window. The
  top-level result explicitly reports
  `score_window_comparability_status=STRUCTURAL_COMPARABILITY_RISK` and
  `score_window_comparability_established=false`. In 2025-02 the observed
  counts are `012922=504` and `021842=125`, with truncation `true` and `false`
  respectively.
- This metadata-only contract change leaves the score formula, weights,
  `120/504` parameters, selections, monthly returns, costs, turnover, and
  compound outputs unchanged. Independent acceptance evidence: focused suite
  **37 passed**; two fixed `--json` runs each emitted **25,699 bytes** and were
  byte-identical; comparison with the prior `HEAD` found no change in core
  scores, selections, monthly returns, or compound outputs.
- The affected formula components are `ann_ret`, `ann_vol`, `max_dd`, `sharpe`,
  `calmar`, and `consistency`. Early `021842` Calmar may be mechanically raised
  by a smaller observed drawdown denominator in its short history; this is not
  a proven causal explanation or an alternative ranking conclusion.
- The fixed baseline remains usable for mechanical reproduction and research
  diagnostics only. Selection frequency, score margins, and returns must not be
  interpreted as stable alpha, investment advice, or a deployable advantage.
- Gate, permission, and `adjusted_nav` states are unchanged: the Gate remains
  blocked, `gate_unlock=false`, all mining/optimization/shadow/production flags
  remain false, and `adjusted_nav` remains unavailable/unknown for this path.

## 2026-08-03 Browser Runtime Recovery And Discovery Pending

- The initial browser attempt failed before discovery because
  `%USERPROFILE%\.codex\config.toml:14:1` rejected the old `[agents]` string
  form with `expected struct AgentRoleToml`; the active file also selected
  `gpt-5.6-luna`.
- After the user-authorized repair, the old `[agents]` block was removed and
  the top-level and CCX models were set to `gpt-5.6-terra`. The pre-edit file
  is preserved at
  `D:\tmp\codex_config_pre_browser_fix_20260803.toml`.
- Browser runtime setup now completes, but `iab` selection returns
  `Browser is not available: iab`; the one permitted backend inspection
  returned `agent.browsers.list() = []`. No tab, session, cookie, credential,
  form submission, or repository data/result write occurred.
- The next required action is an external Codex/browser-service restart, after
  which backend discovery may be retried. Do not switch to Chrome or bypass
  the in-app browser boundary implicitly.

## 2026-08-03 QDII1 Official Route Repair r6

- Status: **bounded read-only repair completed; no transport improvement; no
  source admission**. The round used only five frozen targets: `017641`,
  `019172`, `019524`, `019547`, and `019736`.
- The four existing official URLs for `017641`, `019172`, `019524`, and
  `019736` each remained `NETWORK_ERROR`. `019547` returned `404` for both
  declared same-host candidates. No host rejection, selected body, or
  interface observation was produced; the output body count was `0/5`.
- Input manifest SHA-256:
  `c3205f3722dc511325091450290cf3a40f7ca89b514ffaebdcc9890e107cde79`.
  The round output is
  `D:\tmp\qdii1_nav_sources_20260803_r6`; its stable evidence SHA-256 is
  `3543e3b3fa27dd5fd813ae6879401900d7b7a1ebe852d3c1184949e112298d25`.
- Offline comparison against the prior official route-repair run returned
  `NO_TRANSPORT_IMPROVEMENT`, comparison SHA-256
  `38460dd1ff1bd2fb46b7d2d3f8e8d7dd22dc3ccac5be064ea0d4e2b0fb6fd271`, and
  next actions of retrying the four network-error routes only after transport
  recovery, or stopping the `019547` route after its finite variants are
  exhausted. The latter condition is now satisfied.
- Repository writes: none. `research_only=true`, `gate_unlock=false`,
  `production_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `BACKTEST_CREDIBILITY_BLOCKED` remain unchanged.

## 2026-07-31 Reproducible Research Reliability Check

- Status: **research resumed by explicit user instruction; reliability not yet
  confirmed; optimization deferred**. The user authorized lightweight local
  research with reproducibility preserved, while keeping trading, Gate,
  deployment, and production behavior disabled.
- The fixed `scripts/research_acc_nav_selection_baseline.py` run remains
  semantically reproducible. Two in-memory runs produced the same canonical
  JSON SHA-256:
  `e48f37948382859cae3d95071862a3abbb16d7641a5e3cb1e99d43d271827030`.
  Focused verification passed: `41 passed` for
  `tests/test_research_acc_nav_selection_baseline.py`.
- Current two-fund pilot result is not a reliability conclusion: 16 effective
  months, strategy compound `1.4194771080`, equal-weight benchmark
  `1.1379060176`, while always holding `012922` compounds to `1.6193474834`.
  Selected-fund beats-the-other rate is `0.625`; score-gap versus next-month
  return-gap Pearson correlation is `-0.3328216922` (`p=0.2078194685`) and
  Spearman correlation is `-0.4852941176` (`p=0.0567177143`). The pilot has
  unequal score histories (`012922` capped at 504 observations versus
  `021842` at 125..425), and remains `acc_nav_research_only` with
  `STRUCTURAL_COMPARABILITY_RISK`.
- Additional focused verification passed: daily-strategy math/constraints
  `21 passed`; backtest as-of/holdings/factor-cache/DCA timing `91 passed`;
  credibility/eligibility/artifact boundaries `44 passed`. The first test
  attempt using an explicitly supplied `D:\\tmp` basetemp hit host permission
  errors (`21 passed, 20 errors`); the same suite rerun with the default temp
  directory passed `41 passed`.
- The pure in-memory QDII factor walk-forward was fail-closed as required:
  93 funds loaded, consisting of 90
  `unit_nav_unadjusted_research_only` and 3 `acc_nav_research_only`; all four
  weighting schemes returned `mixed_nav_basis_rejected` with zero periods.
  The CLI path also writes a run timestamp into
  `results/walkforward_results.json` and has no focused coverage, so it is not
  yet a strict byte-reproducible research entrypoint.
- **Quick unit-NAV feasibility run (2026-07-31):** the 90-fund
  `unit_nav_unadjusted_research_only` cohort was tested separately in the pure
  in-memory walk-forward (`train=12` months, `test=3` months, `top_k=10`,
  4 dated NAV factors, 29 periods). Equal weighting returned `-11.60%` versus
  the full-pool benchmark `+27.13%`; registry IC weighting returned `-11.57%`;
  dynamic train-period IC weighting returned `+6.49%` versus the same benchmark;
  ICIR produced `no_valid_period`. The dynamic result was reproduced twice with
  canonical JSON SHA-256
  `9f14a10dcd2e02c21e3f1f478dfc624544209e9fd0903c2d2e55870a3f735036`.
  Interpretation: the current factor algorithm is mechanically runnable and
  reproducible on the larger same-basis cohort, but it does **not** pass the
  quick feasibility screen; it underperforms the simple equal-weight benchmark
  in this unit-NAV experiment. This is not a final total-return conclusion
  because unit NAV omits the accumulated/dividend basis.
- Next research order is fixed: (1) isolate one NAV basis and freeze its input
  manifest, (2) compare fixed, equal-weight, and score-selected controls over
  multiple time splits and a sufficiently broad same-basis universe, (3) add a
  stdout-only deterministic walk-forward path and focused tests, then (4) only
  after those checks consider pre-registered optimization. No automatic tuning
  or Gate change follows from this cutpoint.

## 2026-08-01 NAV Fetcher Remaining-Field Support

- Status: **fetch-layer implementation complete and focused verification passed;
  research credibility unchanged**. This work makes the local collection
  interfaces able to preserve the remaining source fields; it does not approve
  a source, repair historical data, make the backtest reliable, or unlock any
  Gate.
- `core/data_fetcher.py` now provides shared metadata attach/load/write helpers.
  NAV metadata is stored in a sidecar named `<nav-file>.metadata.json`; the
  SHA-256 is calculated from the actual CSV bytes written; absent source fields
  remain `null`; `acc_nav` is never promoted to `adjusted_nav`; and adjusted
  NAV requires explicit semantic evidence.
- The shared behavior is wired into the main NAV collection entrypoints:
  `scripts/build_universe.py`, `scripts/expand_universe.py`,
  `scripts/fetch_10y_data.py`, `scripts/disciplined_selection.py`,
  `scripts/optimize_weights.py`, and `core/utils.py`. The manifest audit in
  `scripts/build_nav_manifest.py` now reports missing source metadata fields.
  Regression coverage was added in `tests/test_nav_fetch_metadata.py`.
- Prior focused verification reported **35 passed** across NAV metadata,
  manifest contract, remaining backtest contracts, fetcher retry, and
  backtest credibility checks; relevant files also passed `py_compile` and
  `git diff --check`. This memory-only update does not rerun those checks.
- The inventory figures recorded above were a historical pre-catalog snapshot;
  they are superseded for current counts by the 2026-08-01 local screening
  run recorded in the Current Snapshot. Source evidence remains incomplete:
  the new catalog does not approve any source, and all rows remain
  `source_credibility_status=UNVERIFIED`.
- The next action is now the prioritized **当前待办** recorded in the Current
  Snapshot: manually audit selected queue entries through the existing packet
  workflow, keep the raw boundary explicit, and preserve
  `research_only=true`, `gate_unlock=false`, `production_allowed=false`, and
  `BACKTEST_CREDIBILITY_BLOCKED`.
- No `data/**` or `results/**` file was written by this implementation unit;
  existing user or historical dirty files in those directories were not
  cleaned. No network, source approval, optimization, Gate unlock, production
  operation, commit, or push occurred.

## 2026-07-30 Targeted Purchase-Status Evidence Workflow Cutpoint

- Status: **docs/memory decision frozen; implementation not started**. The
  candidate-fund lane will use human-pointed, Agent-assisted collection rather
  than a full-market or daily automatic collector. A task identifies fund code,
  missing fields, target purchase channel, and a bounded search budget.
- AkShare `fund_purchase_em()` is a lead only. The 2026-07-30 read-only probe
  returned 27,087 rows and exposed purchase status, redeem status, next-open
  date, minimum purchase amount, daily cumulative limit, fee, and a partial
  report-time field. It returned `012922` as `暂停申购` with limit 10/minimum
  10 and `021842` as `限大额` with limit 100/minimum 10; both report times were
  the incomplete value `07-29`. Existing Jisilu QDII and Eastmoney QDII
  estimation probes did not match these two funds. These observations are not
  approved channel evidence.
- The future task flow must use fund code as identity, verify formal name and
  share class, separate `observed_at` from source-reported time, normalize
  status to `OPEN | LIMITED | PAUSED | UNKNOWN | CONFLICT`, require explicit
  currency/limit basis/channel for a usable limit, freeze raw evidence plus
  source locators and hashes under a dated `D:\tmp` packet, and require human
  adoption before exporting the scanner CSV. Default search stop is two source
  classes or 15 minutes per fund; unresolved cases remain `UNKNOWN`.
- No code, production data, `data/**`, `results/**`, trade, Gate, or memory
  integration was authorized by this cutpoint. The existing four
  `results/interface_probe_*.csv` files are retained as probe artifacts and
  are not adopted as candidate input.

## 2026-07-29 Personal Research Frontend Manual Confirmation 05c Acceptance

- Status: **scheduler accepted, restricted implementation only**. The
  implementation is limited to
  `strategies/personal_research_frontend_manual_confirmation.py`, exactly the
  user's authorized whitelist. No other file was modified by the execution or
  review agents.
- A `gpt-5.6-luna` / `max` execution agent reached `finalized`. It added
  immutable research-snapshot normalization, research-plan adoption state
  handling, and the existing isolated 04b/04c adapter. It preserves
  `execution_allowed=false`, `automatic_order_allowed=false`, and
  `gate_unlock=false`; it has no UI, scheduler, recommendation, ledger,
  database, network, confirmed-buy, or production connection.
- The execution agent reported `91 passed, 1 skipped` for the focused
  regression evidence. Date, adoption, replay, record-conflict, concurrency,
  freeze, path-failure, write-failure, import, compilation, and forbidden-
  connection checks passed. One host symlink test was skipped.
- An independent `gpt-5.6-luna` / `max` review first found two contract issues;
  the executor repaired both within the whitelist. The follow-up independent
  review returned `findings=none` and **`ACCEPT`**.
- A dedicated 05c test file was not created because it was outside the
  explicit whitelist. The reviewer accepted this as a disclosed residual
  verification risk for this restricted unit; it does not authorize expanding
  the file scope.
- No commit, push, Gate change, deployment, production action, real financial
  data operation, or real personal-record write occurred. The global financial
  state remains fail-closed.

## 2026-07-25 Personal Research Frontend Manual Confirmation 05a/05b Acceptance

- Status: **scheduler accepted, design only**. The active design mainline is
  `personal_research_frontend_manual_confirmation`; no implementation is
  authorized by this acceptance.
- Accepted 05a artifact:
  `docs/personal_research_frontend_manual_confirmation_design_05a.md`, SHA-256
  `6fc59aafffb8054b70b0f711899e8a0b6bda771934d5d525d3d38eb8b911049f`.
- Accepted 05b review artifact:
  `docs/personal_research_frontend_manual_confirmation_review_05b.md`, SHA-256
  `555fdd002351fa07cb7764dc38579d80ff758d31ac5c30bd526d967839818b2c`.
- The accepted future flow is research candidate display -> immutable local
  snapshot freeze -> research-plan adoption -> user acts manually on an
  external platform -> user enters actual facts -> existing 04b/04c
  `USER_SELF_ATTESTED` append. Adoption alone creates no personal record.
- A nonzero `candidate_amount` is permitted only as research display data. It
  must never prefill or replace `actual_cash_flow_c`; execution, automatic
  orders, Gate unlock, broker connection, deployment, and confirmed-buy claims
  remain forbidden.
- The user selected the first-version field boundary: no NAV/price,
  `nav_or_price`, `shares`, or transaction-quantity UI/API/persistence fields.
  `share_class` remains required only as a research-snapshot fund-class label.
  Personal-record input is restricted to the current eight 04b `INPUT_FIELDS`.
- Independent review found no blocking contract inconsistency. Source symbols,
  field sets, statuses, 04c append semantics, fail-closed behavior, target-file
  scope, and whitespace were checked. No tests were run because this was a
  docs-only review; no code, data, results, database, ledger, Gate, deployment,
  commit, or push action occurred.
- Next work requires a new, explicit, narrowly scoped implementation
  authorization. The design acceptance does not relax the accepted 04e
  isolation at runtime until such an implementation is separately completed,
  verified, and accepted.
- User day-end instruction: **`PAUSED_BY_USER_2026-07-25`**. No implementation
  unit follows automatically today. The sole resume condition is a future
  explicit user request that defines the next scope and authorization; until
  then, preserve the worktree and all Gate/runtime boundaries unchanged.

## 2026-07-22 Personal Daily Strategy Self-Attested Personal Log 04a Independent Acceptance

- Status: **scheduler accepted, docs-only personal-log contract**. The
  untracked artifact
  `docs/personal_daily_strategy_self_attested_personal_log_contract_04a.md`
  has SHA-256
  `14e18a78cff676b662090020e3bcf4472fec64002553ab3b7cd84389ce1d9e9e`.
  It is a 423-line ASCII LF file with a final newline and no trailing
  whitespace. It creates no code, database record, CLI, UI, migration, or
  personal-log data.
- Independent review confirms the contract cleanly separates the new
  `USER_SELF_ATTESTED` / `PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY`
  namespace from the 03d3/03f high-assurance path. Its only accepted record
  states are `SELF_ATTESTED`, `CONSISTENCY_CHECKED`, `REJECTED`, and
  `ALREADY_RECORDED`; none means verified execution, authority-proven cash,
  independent confirmation, settlement, or Gate permission. It requires
  explicit user input, exact optional `before - C == after` decimal checking,
  local idempotency, and optional non-authoritative hash-chain integrity.
- The contract forbids automatic or inferred events, legacy CSV/ledger/trades,
  holdings, recommendation/model outputs, dashboard/T-trading/`--execute`,
  UI clicks, timestamps, and caller UUIDs from supplying event facts. It
  prohibits migration/backfill and requires distinct types, tables, and
  namespaces, with no adapter, lookup, promotion, conversion, or evidence
  exchange between self-attested records and high-assurance confirmed buys.
- Verification: independently recomputed target SHA-256 matches above. The
  document has `0` non-ASCII bytes, `0` CR bytes, final byte `LF`, and `0`
  trailing-whitespace matches. `git diff --no-index --numstat` reports `423`
  additions; no-index whitespace checking has no whitespace diagnostic. Its
  exit `1` is expected for an untracked added file compared with `/dev/null`.
  No runtime test applies to this docs-only contract; no strategy, backtest,
  database, migration, Gate, network, or evidence operation was run. The broad
  worktree remains independently dirty and unrelated changes were not altered
  as 04a scope.
- Boundary unchanged: the high-assurance confirmed-buy mainline remains
  `REJECTED` / blocked until real locally verifiable evidence and a separately
  authorized implementation exist. `code_ready=false`,
  `nonzero_daily_amount_allowed=false`, zero real confirmed-buy writes, and all
  existing Gate states remain binding. This acceptance authorizes no personal
  log implementation, data write, recommendation/Gate integration, commit, or
  push. The next optional unit is a separately authorized pure validation core;
  it must remain non-persistent and isolated from all existing ledger paths.

## 2026-07-22 Personal Daily Strategy Self-Attested Personal Log 04b/04c Independent Acceptance and Day-End Pause

- Status: **scheduler accepted**. The untracked 04b pure validation core is
  `strategies/self_attested_personal_log.py` (SHA-256
  `5e6f0f76509633ef346881b64186c441fbbdc6d9c88e994dc7080578a062a4c7`)
  with `tests/test_self_attested_personal_log.py` (SHA-256
  `5714bbf89695ceced7ef826f46403bb51a6a7703c4a0eb050d10fd617389c57f`).
  The untracked 04c local store is
  `strategies/self_attested_personal_log_store.py` (SHA-256
  `ebe979910ae22515bba7fa4790c7fad05a69829475c9d233dcf34ddcb119dc14`)
  with `tests/test_self_attested_personal_log_store.py` (SHA-256
  `54e86cc390874547c78b29e187c23f82ad784f12a34417b2045729fb4ebac077`).
- Independent acceptance review: 04c calls the 04b public validation API for
  both stored records and submissions, persists only the fixed personal-log
  JSON envelope, serializes finite Decimal values as deterministic plain
  non-exponent strings,
  rejects duplicate JSON keys, corrupt/unknown envelopes, bad record status,
  invalid time, aliases to legacy-shaped rows, duplicate event ids, and reused
  receipt references. It leaves bytes unchanged on replay, rejection, and
  corrupt-store detection. It requires an explicit existing parent path,
  rejects a store symlink, uses an exclusive directory lock, writes and fsyncs
  a same-directory temporary file, then atomically calls `os.replace`; a
  simulated replace failure preserves the original and cleans the temporary
  file and owned lock. The module is only referenced by its focused tests and
  has no database, ledger, recommendation, confirmed-buy, or Gate integration.
- Verification rerun by the scheduler: `python -B -m pytest -q
  tests\\test_self_attested_personal_log_store.py --basetemp
  D:\\tmp\\codex_04c_acceptance_20260722 -p no:cacheprovider` returned
  `39 passed, 1 skipped`; `python -B -m pytest -q
  tests\\test_self_attested_personal_log.py --basetemp
  D:\\tmp\\codex_04b_acceptance_20260722 -p no:cacheprovider` returned
  `52 passed`. Both 04c files compile, are ASCII-only, LF-only, final-LF, and
  have no trailing whitespace; `git -c core.autocrlf=false diff --no-index
  --check` produced no whitespace diagnostics for either untracked file.
  The broad dirty worktree was preserved and no unrelated file was changed.
- Residual risk: the symlink rejection test is skipped on this Windows host
  because symlink creation permission is unavailable; its code path was
  statically reviewed (`lexists` plus `lstat` rejects symlinks before locking
  or writing). Directory durability after `os.replace` is not fsynced, and
  stale lock recovery is intentionally absent; both require a separate design
  and authorization if future use warrants them. This acceptance does not
  assert external truth, transaction execution, authority evidence, or
  confirmed-buy eligibility.
- **Day-end TODO / authorization boundary:** pause after 04c. Do not add a
  CLI, UI, automatic caller, scheduler integration, migration, hash chain,
  edit/delete model, cross-log import, recommendation use, Gate use, database
  use, or confirmed-buy adapter without a new explicit scoped authorization
  and a fresh design/review prompt. The high-assurance mainline remains blocked
  until a real locally verifiable authority/confirmation/registry packet exists
  and a separately authorized implementation is accepted. No commit or push is
  authorized by this record.

## 2026-07-23 Personal Daily Strategy Self-Attested Personal Log 04d Remediation Cutpoint

- Status: **finalized pending independent reacceptance**. The prior independent
  review rejected the 04d design. Its rejected SHA-256 was
  `603516ada337ded3d78df045ef73cb4a00341521fba39e2dfaa4aa7c30209a0b`.
- Four findings were closed:
  - state and authorization were ambiguous;
  - CLI input, output, exit-code, and stderr contracts were incomplete;
  - Windows path syntax and optional-field presence were not deterministic;
  - reason mappings, D04 coverage, references, and memory mainlines were
    incomplete or conflicting.
- The repaired
  `docs/personal_daily_strategy_self_attested_personal_log_design_04d.md`
  now freezes the only append command, fail-closed argument parsing, exact
  optional key presence, source-accurate 04b/04c reason mapping, exit codes
  0/1/2/3, compact JSON field order/types, fixed message_zh values, fixed help
  and internal-error channels, the deterministic Windows local-drive
  preflight, original-path handoff to 04c, financial isolation, residual risk,
  and D04-01 through D04-50.
- The document retains `document_phase=DESIGN_ONLY`,
  `implementation_authorization=conditional_user_authorization_received_pending_04d_independent_acceptance`,
  `implementation_allowed_now=false`, and
  `implementation_ready=pending_independent_acceptance`. The user's condition
  is that a later independent 04d `ACCEPTED` result permits the restricted 04e
  CLI; the current executor still has no CLI authority. This condition is not
  confirmed-buy, Gate, nonzero-recommendation, or financial-execution
  authorization.
- The readiness result is
  `finalized_pending_independent_reacceptance`; optional-field presence is no
  longer a decision blocker. The only next action on the personal-log mainline
  is independent re-verification of repaired 04d. This cutpoint does not report
  `ACCEPTED` and does not authorize 04e.
- The high-assurance confirmed-buy path remains separately blocked and still
  requires real verifier, registry, authority, and confirmation evidence.
  `code_ready=false`, `nonzero_daily_amount_allowed=false`, both fund
  recommendations remain `0`, manual execution remains disabled,
  confirmed-buy writes remain `0`, Gate state is unchanged, nothing is deployed,
  and no real personal record was written.
- 04a/04b/04c source and focused-test files were read only and remain outside
  this docs-only change. No Python code or test was changed, no Python test was
  rerun, no data/results/database was written, and no file was staged,
  committed, or pushed.

## 2026-07-23 Personal Daily Strategy Self-Attested Personal Log 04d Second Remediation Cutpoint

- Status: **finalized pending independent reacceptance**. The current execution
  state is
  **04d_repaired_second_finalized_pending_independent_reacceptance**. The
  pre-second-remediation candidate
  docs/personal_daily_strategy_self_attested_personal_log_design_04d.md had
  SHA-256
  c15fe9c0daf9b3cf929f28d03f3738f5539fe21005c46e737bbb2fc89520f0f3; the
  repaired second-remediation SHA-256 is
  6f2c524545a8e6d68e4bd057cc0a0e63e8d5d8ec69f95ae92c4a2c32ae531c6e.
- The new independent review findings were four substantive contract problems:
  the same event and receipt conflict reasons had two possible origins with
  conflicting exit expectations; CLI optional-field presence was confused with
  the 04c persisted JSON envelope; a missing parent was labelled with the
  wrong 04c reason; and help invocation, exact stdout bytes, and parser failure
  behavior were incomplete.
- The reason decision is conservative and source-accurate: the current 04c
  public result has no origin context, so STORE_EVENT_ID_CONFLICT and
  STORE_RECEIPT_REFERENCE_CONFLICT are both local store conflicts and always
  exit 3. STORE_SUBMISSION_INVALID remains exit 2. A future new-submission-only
  exit-2 mapping requires a separate 04c public reason change, new design, and
  new acceptance; the CLI must not guess.
- The optional-field decision separates two layers: an absent balance option is
  absent from the CLI submission mapping, while a successful 04c JSON record
  still contains balance_before and balance_after with JSON null. Null is not a
  user balance, balance proof, cash proof, or external verification. Rejected
  requests create no record and preserve existing store bytes.
- The path decision is frozen to current 04c behavior: a missing parent returns
  STORE_PATH_INVALID and exit 3 without creating a parent, store, lock, or temp;
  an existing parent path that is not a directory returns STORE_PARENT_INVALID
  and exit 3 without changing its bytes or creating lock/temp artifacts.
- The help decision freezes exactly four invocations:
  python -m strategies.self_attested_personal_log_cli --help,
  python -m strategies.self_attested_personal_log_cli -h,
  python -m strategies.self_attested_personal_log_cli append --help, and
  python -m strategies.self_attested_personal_log_cli append -h. They share
  one complete HELP_TEXT byte sequence, UTF-8 output, one final LF, empty
  stderr, no JSON, no 04b/04c call, and no file side effect. Other help forms
  return CLI_ARGUMENTS_INVALID and exit 2. Missing option values, missing
  required options, empty required text, ASCII-whitespace required text, empty
  receipt, and balance missing-value behavior are each frozen in D04.
- The global financial and authorization state is unchanged:
  code_ready=false, nonzero_daily_amount_allowed=false, both fund amounts
  remain 0, manual execution remains disabled, confirmed-buy writes remain 0,
  Gate state is unchanged, nothing is deployed, and no real personal record
  was written. The CLI is not implemented and this unit is not
  implementation-ready.
- 04a/04b/04c and their focused tests remain read-only baselines. This unit is
  docs-only, does not run Python tests, reuses the prior 52 passed and
  39 passed, 1 skipped evidence while those files remain unchanged, and
  remains pending the next independent 04d reacceptance. It is not ACCEPTED and
  does not authorize 04e, a Gate change, or financial execution.

## 2026-07-23 Personal Daily Strategy Self-Attested Personal Log 04d Independent Acceptance

- Status: **ACCEPTED**, independently re-verified as a design-only contract.
  The candidate SHA-256 was
  `6f2c524545a8e6d68e4bd057cc0a0e63e8d5d8ec69f95ae92c4a2c32ae531c6e` and
  matched the submitted candidate. The prior candidate SHA-256 was
  `c15fe9c0daf9b3cf929f28d03f3738f5539fe21005c46e737bbb2fc89520f0f3`.
  After the acceptance metadata-only update, the final 04d SHA-256 is
  `a0f9d27f82b56113d87d0e5eb539b08fc26af7adc40fdd88b876738be9479508`.
- Independent evidence: the actual 04b/04c call path was traced through
  `append_self_attested_submission`, `_load_store`, the 04b evaluator,
  `_map_validation`, `_store_rejection`, and the public result's `validation`;
  both conflict reasons were confirmed to lack origin context and therefore
  map only to exit 3. Optional CLI presence was checked separately from the
  fixed 04c JSON envelope, and the missing-parent / parent-file reasons were
  checked against the current 04c source and fixture construction.
- Independent evidence also confirmed all 50 unique continuous D04 rows with
  12 non-empty columns, the fixed 11-field JSON order, the four exact help
  invocations, and decoded HELP_TEXT of exactly 615 UTF-8 bytes with one final
  LF, no BOM, and no CR. Required links, Section references, Windows path
  examples, reason/exit mappings, and ASCII/LF/trailing-whitespace checks
  passed. The accepted baselines remained unchanged: 04a
  `14e18a78cff676b662090020e3bcf4472fec64002553ab3b7cd84389ce1d9e9e`,
  04b source `5e6f0f76509633ef346881b64186c441fbbdc6d9c88e994dc7080578a062a4c7`,
  04b tests `5714bbf89695ceced7ef826f46403bb51a6a7703c4a0eb050d10fd617389c57f`,
  04c source `ebe979910ae22515bba7fa4790c7fad05a69829475c9d233dcf34ddcb119dc14`,
  and 04c tests `54e86cc390874547c78b29e187c23f82ad784f12a34417b2045729fb4ebac077`.
- 04e remains unimplemented and has not been independently accepted. The
  only next permitted action is the separately scoped restricted 04e CLI
  implementation, using standard-library code and only the accepted 04c
  public append API. This acceptance does not authorize UI, scheduler,
  recommendation, ledger, database, network, confirmed-buy, or Gate behavior.
- All financial fail-closed state remains binding: `code_ready=false`,
  `nonzero_daily_amount_allowed=false`, both fund amounts remain `0`, manual
  execution remains disabled, confirmed-buy writes remain `0`, Gate state is
  unchanged, nothing is deployed, and no real personal record was written.
  No Python tests were rerun because the accepted 04b/04c source and focused
  test hashes were unchanged; prior evidence remains `52 passed` and `39
  passed, 1 skipped`. No code, test, data, results, database, staging,
  commit, or push action was performed by this acceptance.

## 2026-07-23 Personal Daily Strategy Self-Attested Personal Log 04e CLI Implementation

- Status: **implemented, verified, pending independent acceptance**. This
  execution unit used the conditional authorization released by the accepted
  04d design and is limited to the restricted personal-log CLI. It does not
  authorize UI, scheduler, recommendation, ledger, database, network,
  confirmed-buy, Gate, deployment, commit, or push behavior.
- Scope is limited to the new files
  `strategies/self_attested_personal_log_cli.py` and
  `tests/test_self_attested_personal_log_cli.py`. The CLI has only the
  `append` operation, accepts only explicit 04d options, performs deterministic
  Windows local-drive syntax preflight, calls the 04c public append API once,
  preserves optional submission-key presence, and emits the fixed 04d result
  and help contracts. It writes only a user-explicit local self-attested JSON
  store and has no production caller. No real personal record was written.
- New CLI SHA-256:
  `4384da9196c3884cb825c2aceef0a83dbaeeeeddd497b2402b6bc50202ed6f50`.
  New test SHA-256:
  `136a2e7c475797d6ceda96bb65bc0f3040d610750d7802680d9ecdefd8412c55`.
  The unchanged accepted baselines remain 04a
  `14e18a78cff676b662090020e3bcf4472fec64002553ab3b7cd84389ce1d9e9e`,
  04b source
  `5e6f0f76509633ef346881b64186c441fbbdc6d9c88e994dc7080578a062a4c7`,
  04b tests
  `5714bbf89695ceced7ef826f46403bb51a6a7703c4a0eb050d10fd617389c57f`,
  04c source
  `ebe979910ae22515bba7fa4790c7fad05a69829475c9d233dcf34ddcb119dc14`,
  and 04c tests
  `54e86cc390874547c78b29e187c23f82ad784f12a34417b2045729fb4ebac077`.
- Focused verification passed with exit `0`, `74 passed, 1 skipped`:
  `python -B -m pytest -q tests\test_self_attested_personal_log_cli.py --basetemp D:\tmp\codex_04e_cli_focused_20260723_4 -p no:cacheprovider`
- Combined verification passed with exit `0`, `165 passed, 2 skipped`:
  `python -B -m pytest -q tests\test_self_attested_personal_log.py tests\test_self_attested_personal_log_store.py tests\test_self_attested_personal_log_cli.py --basetemp D:\tmp\codex_04e_cli_combined_20260723_2 -p no:cacheprovider`
- Real subprocess verification passed for the four exact help invocations,
  identical 615-byte UTF-8 HELP_TEXT with 25 LF and no CR, minimal append,
  exact replay, input rejection, corrupt JSON, missing parent, existing lock,
  both conflict reasons with exit `3`, and repeated byte-identical rejection.
  Output projection, exit mapping, optional-key presence, no-sensitive-input
  output, import isolation, dependency/financial-surface scan, compilation,
  source HELP_TEXT comparison, UTF-8/LF/final-LF/trailing-whitespace checks,
  target diff checks, and temp lock/temp/cache checks passed.
- The CLI and 04c Windows symlink fixtures were skipped because host symlink
  creation is permission-dependent; this remains a host-level residual risk.
  `data` fingerprint remained
  `f1290b7bb0a7454416f1cdf74c6fb4ff93db88940d50f735a0a8fa5b4568f342`
  (`33323` files, `1432775310` bytes); `results` fingerprint remained
  `30e2a74bf581da86d45418309b1135d5186af779107a7c7ebf29d2b7464ded08`
  (`131` files, `29946460` bytes); `data\positions.db` remained
  `40283380A5308579CA305B8C9DF1C8DD633880066EE967AE6D9BC4D053162CF5` and
  `data\trading.db` remained
  `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855`.
  No Python test, subprocess, or import touched those surfaces.
- Financial state remains binding and unchanged:
  `code_ready=false`, `nonzero_daily_amount_allowed=false`, both fund
  recommendations remain `0`, manual execution remains disabled,
  confirmed-buy writes remain `0`, Gate state is unchanged, nothing is
  deployed, and 04e has not been independently accepted.

## 2026-07-24 Personal Daily Strategy Self-Attested Personal Log 04e Independent Acceptance Cutpoint

- **Independent acceptance conclusion: `REJECTED`.** The 04e CLI is
  implemented and its own verification evidence is recorded, but independent
  acceptance rejected the candidate. The authoritative memory state remains
  **`04e_implemented_verified_pending_independent_acceptance`**. 04e must not
  be recorded as `ACCEPTED` until the findings below are fixed and a later
  independent acceptance passes.
- Acceptance objects:
  - CLI: `strategies/self_attested_personal_log_cli.py`
  - Tests: `tests/test_self_attested_personal_log_cli.py`
  - CLI candidate SHA-256:
    `4384da9196c3884cb825c2aceef0a83dbaeeeeddd497b2402b6bc50202ed6f50`
  - Test candidate SHA-256:
    `136a2e7c475797d6ceda96bb65bc0f3040d610750d7802680d9ecdefd8412c55`
  - Accepted 04d SHA-256:
    `a0f9d27f82b56113d87d0e5eb539b08fc26af7adc40fdd88b876738be9479508`
- Recorded verification evidence:
  - focused CLI tests: `74 passed, 1 skipped`;
  - combined 04b/04c/04e regression: `165 passed, 2 skipped`;
  - the Windows symlink skip was caused by insufficient host permission;
  - all four help forms exited `0`, produced `615` bytes and `25` LF bytes,
    and wrote empty stderr;
  - append/replay, conflicts, corrupt store, missing parent, existing lock,
    stdin rejection, deterministic output, subprocess, and isolation probes
    were executed;
  - `data` and `results` fingerprints were unchanged before and after:
    `data=f1290b7bb0a7454416f1cdf74c6fb4ff93db88940d50f735a0a8fa5b4568f342`
    with `33323` files and `1432775310` bytes, and
    `results=30e2a74bf581da86d45418309b1135d5186af779107a7c7ebf29d2b7464ded08`
    with `131` files and `29946460` bytes;
  - `data\positions.db` SHA-256 remained
    `40283380A5308579CA305B8C9DF1C8DD633880066EE967AE6D9BC4D053162CF5`;
    `data\trading.db` SHA-256 remained
    `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855`;
  - this execution unit changed no code, tests, `data`, `results`, or database,
    and did not stage, commit, or push anything.
- **Unresolved finding 1 - result semantic combination:**
  `strategies/self_attested_personal_log_cli.py:239` currently checks only that
  `status` is in the allowed set and `appended` is boolean. It does not validate
  the semantic combination. A controlled `ALREADY_RECORDED + appended=true`
  result and a controlled `SELF_ATTESTED + appended=false` result can still
  exit `0`. An inconsistent store result can therefore be projected as a
  success, violating fail-closed behavior and result-meaning consistency.
  Minimum fix: freeze the legal `appended` combination for every allowed
  status, reject inconsistent combinations without a successful exit, and add
  tests for both normal and contradictory combinations.
- **Unresolved finding 2 - frozen normal JSON bytes:**
  `tests/test_self_attested_personal_log_cli.py:90` checks JSON fields, order,
  LF, and CR, but does not independently compare frozen raw bytes for normal
  JSON. A regression in compact separators, `ensure_ascii`, or the fixed
  serializer can therefore pass parsed-field checks. Minimum fix: freeze and
  compare expected raw bytes for at least one each of `SELF_ATTESTED`,
  `CONSISTENCY_CHECKED`, `ALREADY_RECORDED`, and `REJECTED`, while retaining
  field-order, type, and final-LF checks.
- **Unresolved finding 3 - damaged-store CLI coverage and real fingerprints:**
  `tests/test_self_attested_personal_log_cli.py:676` covers only a conflict from
  a new submission. It does not exercise, through the CLI, an existing corrupt
  store containing a duplicate event or a duplicate receipt. The current
  `data`/`results` protection is mainly source-string scanning rather than an
  actual before/after fingerprint assertion. Minimum fix: build each damaged
  store, invoke the CLI, assert exit `3`, reason, stdout/stderr, and unchanged
  original bytes for both duplicate cases; in focused tests record actual
  `data`/`results` file counts, total bytes, and key database hashes before and
  after, without writing real `data`/`results`.
- **Next execution unit TODO - restricted personal log only:**
  1. Fix the CLI store-result `status`/`appended` semantic combinations.
  2. Add frozen raw-byte tests for normal JSON output.
  3. Add the damaged-store duplicate-event CLI end-to-end test.
  4. Add the damaged-store duplicate-receipt CLI end-to-end test.
  5. Add actual before/after `data`/`results` fingerprint assertions.
  6. Rerun focused CLI tests, the 04b/04c/04e combined regression, independent
     subprocess checks, and `data`/`results`/database isolation checks.
  7. Repeat independent 04e acceptance.
- Every TODO above remains limited to `self-attested personal log`; it must not
  touch confirmed-buy or Gate, change `code_ready`, permit nonzero suggestions,
  authorize real financial execution, or stage, commit, or push. It also does
  not authorize real personal-record writes, UI, scheduler, `list`/`edit`/
  `delete`, import, migration, or a financial-system connection.
- **Reusable evidence rule:** the prior 04a/04b/04c hashes, accepted 04d hash,
  focused and combined results, exact help bytes, subprocess checks,
  `data`/`results` fingerprints, and `positions.db`/`trading.db` hashes may be
  reused only if the target 04e code and test hashes remain exactly unchanged.
  Reusing that evidence does not change this `REJECTED` conclusion and must not
  be described as 04e `ACCEPTED`.
- **End-of-day stop state:** current state is
  **`04e_implemented_verified_pending_independent_acceptance`** and the
  independent acceptance conclusion is **`REJECTED`**. Today's work stops
  here: 04e acceptance was not completed, no code was fixed, no new tests were
  run, no `data`/`results`/database was written, no financial execution
  occurred, and nothing was staged, committed, or pushed. The next execution
  unit starts with the 04e fixes above.

## 2026-07-24 Personal Daily Strategy Self-Attested Personal Log 04e Formal Acceptance

- **Orchestrator state: `ACCEPTED`.** This is the formal acceptance cutpoint
  after the preceding 2026-07-24 `REJECTED` cutpoint, which remains preserved
  above as historical fact. The three recorded findings are closed.
- Acceptance objects and fixed SHA-256:
  - CLI `strategies/self_attested_personal_log_cli.py`:
    `13929981759D92EC2F27B58580593C71E8E6F75435318EBCD2F9A11F4892C10D`
  - Tests `tests/test_self_attested_personal_log_cli.py`:
    `D4EE3477107682276689A1072D20B6E851F8CC348DDE3B76FD2C07EA36663466`
- Accepted verification evidence: focused CLI `86 passed, 1 skipped`;
  combined 04b/04c/04e `177 passed, 2 skipped`; the added scenarios
  `11 passed, 76 deselected`; `py_compile`, all 8 state combinations, all
  four frozen JSON byte checks, both damaged-store subprocess cases, and the
  help, isolation, and boundary checks passed.
- The `data` and `results` before/after snapshots and both database snapshots
  are identical. `git diff` checks produced no diagnostic. No code, tests,
  `data/**`, `results/**`, or database content was changed, and nothing was
  staged, committed, or pushed.
- The Windows symlink fixture was skipped because the host lacks symlink
  creation permission; this remains a platform residual risk.
- **Acceptance scope is only the isolated 04e CLI.** It does not authorize
  real personal-record writes, UI, scheduler, `list`/`edit`/`delete`, import,
  migration, or connections to recommendation, ledger, database, or
  confirmed-buy surfaces. `code_ready=false`,
  `nonzero_daily_amount_allowed=false`, Gate is unchanged, confirmed-buy and
  the high-assurance path remain blocked, and nothing is deployed.
- This acceptance does not authorize any automatic transition to 04f or real
  use. No next-feature authorization has been granted.

## 2026-07-24 Personal Daily Strategy Self-Attested Personal Log 04f Design Abort And Day-End Stop

- **Status: `ABORTED_BY_USER`; no 04f artifact exists.** The proposed
  docs-only read-only-viewer design unit was directly stopped by the user after
  an issue was encountered. The design file was not created, and no 04e file,
  test, local store, `data/**`, `results/**`, database, or financial surface
  was changed by the aborted unit.
- The accepted 04e boundary remains authoritative and unchanged: isolated CLI
  only, no real personal-record use, no UI, scheduler, list/edit/delete,
  import, migration, recommendation, ledger, database, confirmed-buy, Gate,
  nonzero recommendation, or deployment authorization.
- No 04f implementation or continuation is authorized by this cutpoint. A
  future 04f design or implementation requires a new explicit user scope and
  independent review plan.
- **End-of-day stop:** no further work is scheduled for this execution unit;
  no tests were run for the aborted 04f design, and nothing was staged,
  committed, or pushed.

## 2026-07-22 Personal Daily Strategy Stage-3 Confirmed-Buy 03f Independent Acceptance

- Status: **scheduler accepted, docs-only offline evidence-admission design**.
  The untracked artifact
  `docs/personal_daily_strategy_stage3_confirmed_buy_evidence_admission_design_03f.md`
  has SHA-256
  `d0639eea71f78eb230ffba66a310899cc84694c198a8e3ea3f08f1d3e80a6db6`.
  It is a 750-line ASCII LF file with a final newline and no trailing
  whitespace. It creates no registry, packet, verifier, schema, writer, or
  runtime artifact.
- Independent review confirms that 03f is consistent with the accepted 03d3
  trust order: new events verify authority proof and derive canonical identity
  and immutable digest first, then verify the event-bound confirmation artifact,
  before any snapshot-consumption classification. The document fixes a closed,
  pinned, versioned trust root; immutable per-file manifest hashes; local proof
  replay; validity and revocation; and effective-dated exactly-one alias/scope/
  snapshot mapping. It rejects free-text identities/digests, mutable network or
  live-balance sources, and all old-ledger/CSV/after-balance/holding/
  recommendation/UI substitutes.
- The paper rejection matrix covers missing or tampered packets, unknown or
  expired/revoked issuers/proofs, invalid freshness or cash scope, ambiguous
  aliases, mismatched confirmation bindings, reused artifacts, and fabricated
  successors. It preserves the split of responsibility: evidence admission does
  not replace candidate, NAV, receipt, P/F/C, balance, idempotency, atomic
  writer, or financial-Gate checks.
- Verification: independently recomputed target SHA-256 matches above. The
  file has `0` non-ASCII bytes, `0` CR bytes, final byte `LF`, and `0` trailing
  whitespace matches. `git diff --no-index --numstat` reports `750` additions;
  no-index whitespace checking has no whitespace diagnostic. Its exit `1` is
  expected because an untracked added file differs from `/dev/null`, not because
  of a validation failure. No runtime test applies to this docs-only artifact;
  no strategy, backtest, database, migration, Gate, network, or real-evidence
  operation was run. The broad worktree remains independently dirty and its
  unrelated changes were not altered as 03f scope.
- Boundary unchanged: no real evidence is admitted and the readiness verdict
  remains `REJECTED`. `code_ready=false`,
  `nonzero_daily_amount_allowed=false`, zero real confirmed-buy writes, and all
  existing Gate states remain binding. No verifier implementation, registry
  creation, schema migration, writer, test implementation, data/results write,
  evidence collection, daily execution, commit, or push is authorized by this
  acceptance. Mainline is paused pending explicit authorization plus an actual
  offline, locally verifiable authority/confirmation/alias-registry evidence
  packet; another prose-only document cannot satisfy those prerequisites.

## 2026-07-22 Personal Daily Strategy Stage-3 Confirmed-Buy 03e Independent Acceptance

- Status: **scheduler accepted, docs-only readiness audit; verdict remains
  `REJECTED`**. The untracked artifact
  `docs/personal_daily_strategy_stage3_confirmed_buy_implementation_readiness_review_03e.md`
  has SHA-256
  `7f9317136ef7ee4695ebbf213e25423bdafde46d3f5467fa4837d9d33da09180`.
  It is a 356-line LF file with a final newline and no trailing whitespace. It
  retains exact Chinese 02d output labels and three typographic quotations; no
  executable artifact or data is embedded in the document.
- Independent review confirms the audit's negative implementation claims against
  the current source: the pure `ConfirmedBuyEvent` and
  `evaluate_ledger_write_allowed()` contain no authority proof, confirmation
  artifact, or one-time-consumption behavior; no runtime implementation matches
  the required verifier/registry, canonical identity, or three-journal names;
  `record_trade()`/`insert_trade()` use the old generic independent-connection
  path; and the legacy `record_dca_from_csv()` path still raises before CSV or
  ledger work. The current database retains the old `trades` natural key and no
  verified event/debit journals or per-writer foreign-key protocol.
- The audit correctly inventories all three future trust boundaries, ownership
  isolation, migration/writer/concurrency preconditions, continued zero-write
  `REJECTED` cases, and forbidden substitutions. It neither treats fixture-only
  verifiers as runtime evidence nor permits old ledger/CSV/after-balance,
  holdings, recommendation, dashboard, T-trading, or default values to supply
  confirmation or cash authority.
- Verification: target `git diff --check` passed; target no-index whitespace
  check produced no diagnostics; no-index numstat is `356` additions. The
  no-index commands exit `1` because the target is an untracked added file, not
  because of whitespace failure. No runtime test applies to this docs-only audit
  and none was run. The broad worktree remains independently dirty; unrelated
  changes were neither reviewed as 03e scope nor altered by this acceptance.
- Boundary unchanged: this acceptance authorizes no registry creation, verifier
  implementation, schema migration, writer, test implementation, ledger/account
  write, data/results write, Stage-4 evidence collection, daily execution, Gate
  change, commit, or push. `code_ready=false` and
  `nonzero_daily_amount_allowed=false` remain binding.
- Next mainline remains paused. Progress now requires both an explicitly scoped
  implementation authorization and real, locally verifiable authority,
  confirmation, and canonical-registry evidence; another prose-only audit does
  not remove those prerequisites.

## 2026-07-22 Personal Daily Strategy Stage-3 Confirmed-Buy 03d3 Independent Acceptance

- Status: **scheduler accepted, docs-only design**. The untracked artifact
  `docs/personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d3_verified_snapshot_confirmation_binding.md`
  has SHA-256
  `ce17d05a3b305f9c133e48ec42cab8ecc4b4b7e34a9fd57b171860b515921ae7`.
  It is a 547-line ASCII LF file with a final newline and no trailing
  whitespace. It replaces only the affected unaccepted 03d1/03d2 cash-pool
  design rules; their non-conflicting requirements remain cumulative.
- Independent protocol review accepts the repair of all 03d2 blockers:
  - after exact `event_id` replay/conflict only, a new event first verifies the
    authority assertion, derives canonical snapshot identity and immutable
    digest, then verifies the event-bound confirmation artifact, and only then
    looks up a consumed snapshot;
  - authority snapshot content excludes `cash_confirmed_at`, receipt, P/F/C,
    after-balance, and other event facts; a signed one-time confirmation
    artifact instead binds `event_id`, verified identity/digest, receipt, C,
    after-balance, confirmation time, manual-success declaration, and frozen
    02d contract identity;
  - verifier-observed aliases, scopes, and authority references resolve through
    evidence-backed registry mappings to exactly one
    `canonical_cash_pool_id` and `canonical_snapshot_reference`; missing,
    stale, ambiguous, or unproven equivalence is `REJECTED` rather than a
    separate spendable namespace.
- The accepted future protocol uses one `BEGIN IMMEDIATE` transaction, durable
  `UNIQUE(canonical_cash_pool_id, canonical_snapshot_reference)`, and durable
  `UNIQUE(user_confirmation_issuer_id, user_confirmation_artifact_id)`. It
  preserves exact replay as `ALREADY_PERSISTED`, same-event change as
  `EVENT_ID_CONFLICT`, validated consumed equal digest as
  `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED`, validated same identity/different
  digest as `CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT`, and invalid assertions or
  artifact replays as generic zero-write `REJECTED`.
- Required future fixtures now cover same verified snapshot with a distinct
  confirmation artifact, forged/unverifiable duplicate identity with no debit
  query, cross-event artifact replay with no snapshot query, alias ambiguity,
  concurrent contention, independent successor snapshot/artifact, exact replay,
  content conflict, and rollback on forced insert failure. No predecessor
  `after`, ledger, CSV, position, candidate, or recommendation may construct a
  successor snapshot or confirmation.
- Verification: target `git diff --check` passed; target no-index whitespace
  check produced no diagnostics; no-index numstat is `547` additions. The
  no-index commands exit `1` because the target is an untracked added file, not
  because of a whitespace failure. Documentation-only review did not run runtime
  tests because the document has no executable dependency. The broad worktree
  remains independently dirty; its pre-existing unrelated changes were neither
  reviewed as 03d3 scope nor altered by this acceptance.
- Boundary unchanged: this acceptance authorizes no writer, migration, schema
  change, ledger/account write, test implementation, data or results write,
  Stage-4 evidence collection, daily execution, Gate change, commit, or push.
  Current real operations remain fail closed with `code_ready=false` and
  `nonzero_daily_amount_allowed=false`; both funds remain zero/non-executable.
- Next mainline is paused pending explicit user authorization for a separately
  scoped unit. Any future implementation must begin from the accepted 03d3
  design and receive fresh implementation, migration, test, and financial-Gate
  authorization; it cannot revive the legacy CSV or automatic write paths.

## 2026-07-22 Personal Daily Strategy Stage-3 Confirmed-Buy 03d2 Independent Review Stop

- Status: **not accepted; targeted 03d3 design repair pending**. The submitted
  docs-only artifact
  `docs/personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d2_cash_pool_anti_double_spend.md`
  has SHA-256
  `7595f2c5f08e98cdc4a2a5286e73da272464db02642543c83d0ea80d65b756bb`.
  It is an untracked 372-line LF file with no trailing whitespace. It changes
  no runtime code, tests, database, frozen contract, Gate, data, results,
  commit, or remote state.
- The 03d2 composite `UNIQUE(cash_authority,
  cash_pool_snapshot_reference)` constraint, one-transaction design, and
  sequential/concurrent/successor fixture intent correctly address the original
  03d1 raw snapshot-reuse gap. The document preserves `code_ready=false`,
  `nonzero_daily_amount_allowed=false`, zero-write current runtime behavior,
  and every legacy-autowrite prohibition.
- **Acceptance blocker 1:** 03d2 classifies a new request against an existing
  snapshot identity before the authority assertion is verified and its digest is
  recomputed. An unverified caller claim can therefore receive a consumed or
  identity-conflict classification. After the exact existing-`event_id` replay
  branches, a future design must verify the authority assertion and derive the
  canonical identity/digest before any snapshot lookup or classification; an
  unverified duplicate must be `REJECTED` with zero new writes.
- **Acceptance blocker 2:** 03d2 includes the per-event `cash_confirmed_at` in
  its alleged immutable snapshot digest while requiring a distinct event not to
  copy that confirmation. Its same-digest consumed fixture is therefore
  contradictory: a changed confirmation produces an identity conflict instead.
  A future design must split verified immutable authority-snapshot content from
  an event-bound, trusted, one-time user-confirmation artifact. The artifact
  must bind at least the event, verified snapshot identity/digest, receipt, and
  confirmation time; a bare caller timestamp is not proof and cannot enforce
  its non-reuse rule.
- The future repair must also state how the registry resolves a canonical cash
  pool across authority aliases, so the same real balance cannot appear under
  two accepted namespaces. It must add fixtures for an unverifiable duplicate,
  a changed confirmation against a consumed identity, confirmation-artifact
  replay, and alias ambiguity, in addition to the existing required cases.
- Verification: independent content and protocol reviews completed; target
  no-index whitespace check has no diagnostics and the final newline exists.
  No runtime test applies to this docs-only review. Global `git diff --check`
  still reports only the pre-existing unrelated `.gitignore:47` blank EOF.
- This review authorizes no writer, migration, ledger write, nonzero amount,
  Stage-4 evidence, Gate change, commit, or push. Only the separately scoped
  docs-only 03d3 repair may proceed, followed by another independent review.

## 2026-07-22 Personal Daily Strategy Stage-3 Confirmed-Buy Write-Path Design Review Stop

- Status: **not accepted; targeted design repair pending**. The submitted unit
  `personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d1` is an
  untracked docs-only artifact at
  `docs/personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d1.md`
  (reviewed SHA-256
  `54DF9F4B0CFD28DAED9E8F626C0291505BF4218385E55B502F13DA5949031F6A`).
  It changes no runtime code, DB schema, frozen contract, Gate, data, results,
  commit, or remote state.
- Scheduler review confirms the revision now makes `event.nav_basis` the sole
  execution-NAV authority; maps each of the five fee semantics to explicit
  receipt-bound `P`, `F`, and `C` without double-counting in `trades`; treats
  shares as receipt provenance rather than a numerical formula; records a
  candidate/confirmed-amount difference as an explicit cash debit; and treats
  `trade_date` as a date-only validation.
- **Acceptance blocker:** the proposed
  `confirmed_buy_cash_pool_debits` table has only a non-unique index on
  `cash_pool_snapshot_reference`, and the proposed `BEGIN IMMEDIATE`
  transaction checks only duplicate `event_id`. It neither consumes a snapshot
  once nor loads, compares, and advances a current cash-pool balance/version.
  Two distinct event ids can therefore submit the same snapshot with
  `before=100`, `C=60`, and `after=40`; each passes its local equality while
  the pair records a total debit of `120`. This conflicts with the frozen
  contract's user-confirmed, fresh, sufficient actual-cash requirement.
- The test matrix covers concurrent replay of the **same** event id, but not
  two distinct ids against one cash snapshot, their concurrent submission, or
  a valid successor/fresh-snapshot path. `BEGIN IMMEDIATE` alone serializes
  SQLite writers; it does not repair the absent balance/version invariant.
- A future, explicitly scoped repair must choose and specify one fail-closed
  anti-double-spend protocol: either make a user-confirmed snapshot a one-time
  uniquely consumed debit, or use an authoritative cash-pool state/lineage with
  atomic compare-and-swap under the transaction. It must add the three missing
  fixture classes above and continue to prohibit cash inference from legacy
  ledger, CSV, snapshots, or recommendations.
- This stop point authorizes no implementation or runtime flow. Current real
  write paths remain rejected/unchanged; `code_ready=false`,
  `nonzero_daily_amount_allowed=false`, and all Gate/production restrictions
  remain in force.

## 2026-07-21 Personal Daily Strategy Stage-3 Legacy Ledger Autowrite Cutoff Acceptance

- Status: **scheduler accepted**. The bounded execution unit
  `personal_daily_strategy_stage3_legacy_ledger_autowrite_cutoff_03c1` is
  accepted only as a fail-closed retirement of the old automatic DCA ledger
  path. It does not create or authorize a confirmed-buy writer, set
  `code_ready=true`, authorize a nonzero amount, change the frozen contract, or
  alter the product Gate.
- Accepted boundary:
  - `run_yfd_012922.bat` and `run_guofu_021842.bat` no longer invoke
    `position_tracker.py record-dca` after a successful strategy process.
  - `strategies.ledger.record_dca_from_csv()` raises before reading a legacy CSV
    or calling a ledger write function.
  - A directly launched `position_tracker.py` parses before project imports and
    rejects every tested valid `record-dca` arrangement with stderr diagnostics
    and exit `2`; `main()` retains the same fail-closed guard. The scheduler
    independently checked subcommand-first, `--fund`-before-subcommand, and
    `--date`-before-subcommand forms. None imported `core.config`, `core.db`,
    `strategies.ledger`, `strategies.t_signal`, or `strategies.snapshot` on the
    rejection path.
  - Ledger-directory creation is delayed to actual snapshot or CSV-export write
    paths, so importing the disabled path does not create the directory.
- Scheduler verification:
  - `python -B -m pytest tests\\test_legacy_dca_autowrite_cutoff.py -q
    --basetemp D:\\tmp\\pds_03c1_scheduler_accept_20260721` -> **13 passed**.
  - `python -B -m pytest tests\\test_daily_pipeline.py
    tests\\test_t_trading_e2e.py -q --basetemp
    D:\\tmp\\pds_03c1_scheduler_related_20260721` -> **44 passed**.
  - `python -B -m py_compile strategies\\position_tracker.py
    strategies\\ledger.py` -> pass.
  - Scoped tracked-file `git diff --check` and the untracked focused-test
    no-index whitespace check -> pass. Whole-worktree `git diff --check` remains
    blocked only by pre-existing unrelated `.gitignore:47: new blank line at
    EOF`; that file was not changed by this unit.
- No wrapper, daily strategy, real daily pipeline, backtest, network/data
  update, ledger operation, contract/Gate action, commit, push, deployment, or
  production action was run or authorized for this acceptance.
- Residual boundary: pre-existing explicit T-trading `--execute` and dashboard
  write paths are outside this unit and remain unchanged. A future explicit,
  separately authorized confirmed-buy event path must be designed against the
  frozen contract; it may not revive this legacy CSV route.

## 2026-07-21 Personal Daily Strategy Stage-3 Downstream Contract Source Cutover Acceptance

- Status: **scheduler accepted**. The bounded execution unit
  `personal_daily_strategy_stage3_downstream_contract_source_fix_03b1` is
  accepted only as a downstream source fail-closed remediation. It does not set
  `code_ready=true`, authorize a contract writer, or authorize a nonzero amount.
- Accepted source boundary: `portfolio.py` and `api/server.py` consume only an
  explicit `contract_file` or a
  `*_{fund_code}_contract_recommendation.csv` source. Configured `detail_file`,
  `latest_file`, and every `*_latest_recommendation.csv` path are not action
  sources. The API limits actionable targets to fixed codes `012922` and
  `021842`; legacy `*_today_buy_amount.csv` data is exposed only as a zeroed,
  non-actionable diagnostic.
- Contract projection boundary: missing fields, invalid amount/date, out-of-
  scope code, invalid gate fields, `eligible=false`, `code_ready=false`,
  `nonzero_daily_amount_allowed=false`, `允许人工执行!=是`, or non-`complete`
  data status all yield amount `0` and action `unavailable`. In particular,
  `contract_ready` must be literal `bool True`; `False`, missing, `"true"`, and
  `1` fail closed. CSV rows are string-valued, so current file outputs stay
  unavailable until a separately authorized typed contract writer/adapter is
  designed and accepted.
- Independent scheduler verification:
  - `python -m pytest -q -p no:cacheprovider
    tests\\test_personal_daily_downstream_fail_closed.py
    tests\\test_daily_signal_simple_api.py --basetemp
    D:\\tmp\\pds_03b1_independent_pytest_20260721` -> **33 passed**.
  - `python -m pytest -q -p no:cacheprovider
    tests\\test_personal_daily_contract.py --basetemp
    D:\\tmp\\pds_03b1_independent_contract_20260721` -> **76 passed**.
  - `python -m pytest -q -p no:cacheprovider
    tests\\test_daily_signal_scope_boundary.py tests\\test_frontend_gate_contract.py
    --basetemp D:\\tmp\\pds_03b1_independent_scope_20260721` -> **21 passed**.
  - Compile of changed runtime/test modules passed. The default two-fund
    resolver probe found `contract_file=False` and no contract source for both
    codes; no `*_contract_recommendation.csv` exists under `results/`.
  - Scoped `git diff --check` passed. Whole-worktree `git diff --check` remains
    blocked only by pre-existing unrelated `.gitignore:47: new blank line at
    EOF`; that file was not changed in this unit.
- No data or results artifact was written in the worktree; no daily strategy,
  backtest, optimization, Gate action, ledger operation, commit, push,
  deployment, or production action was performed. The frozen-contract SHA-256
  remains `3670a10268075ad128245c39aee2ac3913474936c4eafc6abf00867826254ae3`.
- Current stop state: both funds remain `code_ready=false`,
  `nonzero_daily_amount_allowed=false`, amount `0`, and manual execution `否`.
  No later mainline unit is implied by this acceptance.

## 2026-07-18 Personal Daily Strategy Contract Freeze And Night Stop Cutpoint

- Status: **scheduler accepted**. Stage 2 is complete and the personal daily
  strategy contract is frozen. The user then requested an evening stop; this
  cutpoint authorizes memory recording only and does not start stage 3.
- Accepted contract:
  `docs/personal_daily_strategy_contract_frozen_candidate_02d.md`, SHA-256
  `3670a10268075ad128245c39aee2ac3913474936c4eafc6abf00867826254ae3`.
  Independent scheduler review confirmed 13 unique and complete decision IDs,
  no trailing whitespace, the field-discipline restriction, strict freshness
  option A, option 11-A, the two-layer eligibility/ledger gate, and the
  separation of `PENDING_STAGE_4_EVIDENCE` from `IMPLEMENTATION_GAP`.
- Scheduler state at acceptance:
  `contract_status=FROZEN`, `contract_frozen=true`, `accepted=true`, and
  `contract_ready=true`. This acceptance covers the contract document only; it
  is not acceptance of the existing runtime implementation or external channel
  evidence.
- Fixed scope: only `012922` and `021842`; daily buy-amount suggestions only;
  the user places every order manually. No automatic order, sell, rebalance,
  T-trading, parameter optimization, Gate change, deployment, or production
  action is authorized. A real ledger write is allowed only after a positive
  confirmed amount, confirmation time, and the user's explicit statement that
  the manual order succeeded.
- Frozen decisions include a user-maintained total cash pool with no fixed
  monthly cap, a user-entered natural-day allocation duration, retained unused
  balance with no automatic replenishment, no fixed fund allocation or user
  monthly/daily aggregate caps, and no automatic addition of two unproven
  channel limits. Suggestions below CNY 10 are zero and are never rounded up.
- `PDS-02A-08` uses strict option A for NAV, purchase status, channel rules,
  China/overseas markets, FX, macro data, and dividend/corporate actions. Missing
  source calendars, expected update times, or `visible_datetime`, and any
  expected-but-missing update, fail closed.
- `PDS-02A-11` uses option 11-A: automatic score pause, anti-chasing, anti-smile,
  K-line, policy signals, returns, and score explanations are diagnostic only
  and cannot enter `eligible`. Future activation requires a contract revision
  plus separate code and test acceptance; optimization cannot choose contract
  parameters for the user.
- `PDS-02A-13` freezes separate gates. `eligible=false` forces
  `建议买入金额_元=0` and `允许人工执行=否`. `ledger_write_allowed` additionally
  requires user status `已确认`, a finite positive confirmed amount, a
  confirmation time, and the user's declaration that the manual order
  succeeded. Recalculation alone must never write a real ledger entry.
- Current execution state remains **blocked**: `code_ready=false` and
  `nonzero_daily_amount_allowed=false`. Known implementation gaps include
  execution-path `fillna(50.0)`, unknown `purchase_status` passing model amount,
  NaN mapping to a minimum amount, missing cash-pool/duration/freshness/channel/
  corporate-action gates, wrapper `record-dca` before user confirmation, no
  user-facing recalculate-without-ledger path, and missing contract-gate tests.
- Stage-4 evidence remains pending for the declared Tencent Licaitong / Ant
  channel paths for both funds: exact product entry, eligibility, minimum and
  rounding rules, fees, limits and sharing, cutoff, confirmation, settlement,
  NAV basis, source identity, effective/visible/expiry times, and references.
- Resume boundary: no further work while stopped. On a future explicit resume,
  the next candidate is a separately authorized stage-3 implementation-and-test
  design against the frozen contract. Do not silently enter evidence collection,
  network access, strategy/backtest/optimization runs, `data/**` or `results/**`
  writes, daily execution, commit, push, deployment, or Gate changes.

## 2026-07-20 Personal Daily Strategy Downstream Source Review And Day-End Stop Cutpoint

- Status: **day-end stop; downstream unit not accepted**. The user requested no
  further work today. `code_ready=false` and
  `nonzero_daily_amount_allowed=false` remain in force; neither fund may emit a
  nonzero suggestion or an actionable manual-execution state.
- Scheduler acceptance: the bounded
  `personal_daily_strategy_stage3_core_freshness_remediation` unit is accepted.
  Independent checks reported `76 passed` for
  `tests/test_personal_daily_contract.py`, compile success, standard-library
  imports only, text hygiene success, and five direct fail-closed probes:
  stale channel rule, insufficient cash, 365-day-old cash timestamps,
  365-day-old source-cycle evidence without expiry, and the nonzero kill switch.
  This acceptance is limited to the pure core and does not make the integrated
  daily workflow code-ready.
- Downstream submission outcome: `portfolio.py`, `api/server.py`,
  `tests/test_personal_daily_downstream_fail_closed.py`, and related focused
  API tests remain **not accepted** despite an independently reproduced
  `97 passed` and compile success. The actual source still permits
  `detail_file` / `*_latest_recommendation.csv` to become an action source and
  permits a row missing `contract_ready` to validate. The focused tests write a
  complete-looking `*_latest_recommendation.csv` and assert `execute`, which
  demonstrates the prohibited bypass rather than closing it.
- Sole resume unit:
  `personal_daily_strategy_stage3_downstream_contract_source_fix_03b1`.
  It may touch only the downstream readers and focused tests: accept only an
  explicit `contract_file` or `*_contract_recommendation.csv`, require a valid
  `contract_ready=true`, prove a fully populated legacy latest row is
  unavailable/zero/non-executable, and leave all actual current output
  unavailable until a later authorized contract writer exists.
- No Stage-4 evidence collection, data/results writes, wrapper/pipeline/ledger
  integration, strategy or backtest run, Gate change, commit, push, deployment,
  or production action is authorized while stopped.

## 2026-07-20 Personal Daily Strategy Stage-3 Core Review Stop Cutpoint

- Status: **not accepted; remediation pending**. The submitted pure-core unit
  remains separate from integration and does not set `code_ready=true`.
- Submitted scope: untracked `strategies/personal_daily_contract.py` and
  `tests/test_personal_daily_contract.py` only. The review made no code,
  contract, Gate, configuration, data, ledger, commit, or push change.
- Independent evidence: the frozen-contract SHA-256 remains
  `3670a10268075ad128245c39aee2ac3913474936c4eafc6abf00867826254ae3`;
  `python -m pytest -q -p no:cacheprovider tests\\test_personal_daily_contract.py`
  reported `74 passed`; `python -m py_compile strategies\\personal_daily_contract.py
  tests\\test_personal_daily_contract.py` passed; AST review found only standard
  library imports and no file, database, network, or ledger API; both submitted
  files have no trailing whitespace and end in a newline.
- The prior rejection probes now fail closed as required: an eight-day-old
  channel rule yields `data_fresh_and_visible=false` and
  `channel_rules_valid=false`; cash below candidate cash flow plus known fee
  yields `cash_fresh_and_sufficient=false`; and a zero-amount, manual-execution
  `否`, nonzero-switch-false row cannot receive `ledger_write_allowed=true`.
- Acceptance blockers: four cash timestamps set 365 days before the decision
  cutoff still produced `cash_fresh_and_sufficient=true`; independently,
  365-day-old NAV strict evidence with a one-day `source_cycle` and no expiry
  still produced `data_fresh_and_visible=true`. Both cases also left
  `eligible=true`. The core must not infer freshness from field presence or a
  declared source cycle without a calculable, still-valid freshness boundary.
- Resume unit: `personal_daily_strategy_stage3_core_freshness_remediation`.
  Touch only the pure core and its focused tests. Add failing fixtures for the
  two probes, require evidence-backed cash freshness and strict-A source-cycle
  freshness without a code default lag, repair the evaluator, then rerun the
  focused test, compile, static boundary check, and the five direct probes.
  Do not begin wrapper/pipeline/ledger integration, evidence collection,
  network/data work, real ledger writes, commit, push, or Gate actions.

## 2026-07-17 Personal Daily Strategy Local Data Inventory Cutpoint

- Status: **scheduler accepted**. The execution agent submitted status
  `finalized`; the scheduler independently reviewed the scope and evidence and
  assigns verdict **`DAILY_STRATEGY_DATA_INCOMPLETE`**.
- Accepted scope: read-only inventory of the actual `012922` / `021842` path
  from `score -> execution_score -> amount -> fee -> shares_bought ->
  portfolio_return -> XIRR`, including local NAV, market/factor inputs,
  purchase constraints, timing semantics, manifests, downstream consumers, and
  failure behavior. No strategy, pipeline, real backtest, optimization, network
  fetch, Gate change, commit, or push was run.
- Scheduler spot-check of the tracked pilot files:
  - `012922`: 1,045 rows, `2022-01-11..2026-07-03`, no duplicate dates or empty
    cells, SHA-256
    `ea64041d91a41cd4bc7de36fb1051b0c1d3ca841fe6cfe704043f74ecdface26`;
  - `021842`: 469 rows, `2024-07-25..2026-07-03`, no duplicate dates or empty
    cells, SHA-256
    `72e039fa85665fefd67a769fb849804541ae3a6d3c4d66c7dd94b00a9842ecd5`;
  - both hashes, row counts, and coverage ranges match
    `docs/nav_historical_manifest.csv`; both have `nav == unit_nav` and
    `acc_nav == unit_nav` for every row, `has_adjusted_nav=false`,
    `return_basis=acc_nav_research_only`, and `production_allowed=false`.
- Actual current entry path remains coupled:
  `daily_strategy.main()` fetches NAV/market data, scores the full history,
  calls `run_backtest(scored, cfg)`, then calls `save_outputs(...)` to write
  summary, daily backtest, suggestion, alert, and latest-buy files under
  `results/**`. A daily amount-only execution path does not yet exist.
- Execution integrity gaps confirmed in code: default `fee_rate=0.0`; the
  wrappers use one-run `cash_budget=3000` with no replenishment cycle;
  `shares_bought = amount / same-day nav`; the same NAV path drives market
  value, portfolio return, and ending value for XIRR; leading/missing scores can
  fall back to 50; and the historical `run_backtest(scored, cfg)` call does not
  receive historical purchase constraints. Latest purchase status can therefore
  limit the displayed latest amount while the historical ledger remains
  unconstrained.
- P0 gaps: no approved adjusted-NAV series; no dividend-event/reinvestment
  chain; no real China/overseas joint calendar or NAV valuation/publication/
  visible/confirmation contract; stale NAV/market/recommendation inputs at the
  `2026-07-17` audit date; no historical effective-dated purchase status and fee
  schedule; and no user-confirmed holdings, cost basis, cash budget, or budget
  replenishment cadence.
- P1 gaps: current breadth is an RSP/SPY proxy rather than verified constituent
  breadth; no target-fund QDII premium series; several local raw market files
  exist but are not wired to the current consumer/schema; local factor rows
  silently lack major market/resonance inputs; and existing outputs do not carry
  complete source identity, checksum lineage, or availability timestamps.
- P2 gaps: optional inputs need effective-from/effective-to and publication/
  available fields; each daily recommendation needs a frozen input manifest and
  reproducible lineage.
- Free public candidate routes exist for manager/CSRC dividend and fund-rule
  notices, exchange calendars, FRED/CBOE/Shiller/PBOC-style market inputs, and
  AkShare transport. None currently closes the required field semantics and
  point-in-time timing contract. User holdings, cash, and replenishment policy
  have no public-data substitute.
- Stage-1 exit condition is satisfied because every material P0/P1/P2 gap is
  tied to a local path or missing dataset and a current consumer. This acceptance
  does **not** mean the data is ready for framework tests or daily execution.
- Next execution unit: `personal_daily_strategy_contract_decision_sheet_02a`.
  It must expose, not infer, all user decisions required before freezing the
  personal strategy contract. No code or data change is authorized in that unit.

## 2026-07-17 Personal Daily Strategy Stage-2 Decision-Sheet Pause Cutpoint

- Status: the bounded execution unit
  `personal_daily_strategy_contract_decision_sheet_02a` is **scheduler
  accepted**; personal daily-strategy stage 2 remains **in progress but paused
  by user**, not accepted.
- Accepted artifact:
  `docs/personal_daily_strategy_contract_decision_sheet_02a.md`, SHA-256
  `81a8bed769768cffd822f76d92a211041439668ad899ca769ccfe47bbdf4f3e4`.
  Independent review confirmed 13 unique decision IDs, nine required fields per
  decision, a 13-line ID-only answer template, and no trailing whitespace.
- Accepted content boundaries:
  - `3000`, current buy ranges, limits, and pause thresholds remain observed
    implementation values, not user-selected money or risk preferences;
  - each fund requires a named manual sales channel plus source identity,
    effective/available/expiry timestamps, and checksum/reference for its
    minimum, fee, limit, cutoff, confirmation, settlement, and NAV rules;
  - `允许人工执行` is a pre-confirmation qualification state, while
    `用户确认状态`, confirmed amount, and confirmation time are separate;
  - monthly budget and actual available cash are execution-critical; holdings,
    cost basis, and position snapshots are position-aware only unless explicitly
    promoted to an execution gate;
  - because current scoring consumes unit-NAV returns, drawdown, momentum, and
    volatility, dividend/corporate-action semantics remain execution-critical
    until a future stage-3 code-and-test change isolates those components;
  - missing or unverified execution-critical evidence forces amount `0` and
    `允许人工执行=否`.
- Stage 2 is not complete: no user-owned answer has been collected, no strategy
  contract has been frozen, and channel-rule facts remain unknown. Acceptance of
  the decision sheet is not acceptance of any parameter, budget, channel, data
  source, recommendation, or execution permission.
- User stop instruction: **do not continue now**. No 02b answer collection, no
  contract write, no framework/data/backtest/observation/execution work, and no
  memory advancement is authorized while paused.
- Resume condition: only an explicit future user request may reopen this
  sequence. The sole resume entry is
  `personal_daily_strategy_contract_user_answers_02b`; it must collect answers
  without inferring financial values and without claiming stage-2 acceptance.
- Gate and permission states remain unchanged: no Gate unlock, no optimization,
  no factor mining, no shadow, no production, no automatic order, and no commit
  or push authorization.

## 2026-07-17 Personal-Use Anti-Misleading Objective Cutpoint

- Status: **scheduler accepted**.
- The user confirmed that the project is for personal use and is not being
  promoted as a product. The target credibility standard is therefore narrowed
  from institution-grade adjusted-NAV source admission to preventing a
  non-technical, fund-inexperienced user from falling into a material
  misunderstanding.
- The active mainline becomes
  **`personal_decision_support_anti_misleading`**. The licensed-terminal route
  becomes **`deferred_not_required_for_personal_use`** and is an optional future
  upgrade, not a prerequisite for continued personal diagnostics.
- Existing `acc_nav_research_only` inputs may be used only with transparent
  labels and limitations. `acc_nav` remains distinct from `adjusted_nav`; the
  source gap is not solved, waived, or retroactively approved.
- Minimum personal-use credibility contract:
  - disclose data source/basis, coverage dates, missing history, cutoff timing,
    and actual score-window lengths;
  - preserve deterministic calculations and reproducible fixed inputs;
  - surface structural comparability risk, especially the observed `504 vs 125`
    window difference, and do not turn incomparable scores into a categorical
    claim that one fund is better;
  - explain output changes and risk measures in plain language suitable for a
    user who does not understand code or fund mechanics;
  - prefer factual diagnostics over a single authoritative-looking composite
    score or automatic action.
- Required non-claims: no stable alpha, future-return promise, fund
  recommendation, investment advice, product-grade credibility, automated
  trading authority, adjusted-NAV approval, Gate unlock, shadow authorization,
  or production authorization.
- The novice-readable anti-misleading diagnostic is implemented and accepted as
  opt-in `--personal-report`. Default text and JSON behavior remain unchanged;
  the report is stdout-only and does not write `data/**` or `results/**`.
- Independent acceptance evidence: focused tests **41 passed**; fixed JSON and
  revised personal report were each byte-identical across two runs at 25,699
  and 3,289 bytes respectively; their SHA-256 values are
  `0947fb875b6ffc33402676fb435656aa73d4130f75e31ae48c460e97ab244210`
  and `9ee40cfe47f691d90b39be67f6432d46030ec318e1e74b460eea259c672ad5b3`;
  target `git diff --check` passed. No score, selection, return, cost, turnover,
  or compound-output behavior changed.
- The first target-user comprehension review identified concrete ambiguity:
  `adjusted_nav` was confused with membership, unequal window lengths were
  confused with missing intermediate months, and the automatic-action boundary
  was not understood to cover T trading or another script. The presentation-only
  revision resolving those points is scheduler accepted. The next step is one
  read-only comprehension recheck of the revised complete report; automated
  tests alone are not evidence that the target user understood it.
- Further work must not change the score formula, tune parameters, construct an
  alternative ranking, expand the fund pool, mine factors, write production
  results, or create automatic buy/sell instructions unless separately
  authorized later.
- Historical adjusted-NAV discovery and vendor-access cutpoints remain retained
  as evidence of what was reviewed. They no longer define the active personal-
  use next step but remain relevant if the user later reopens productization,
  external distribution, institutional credibility, or Gate admission.

## 2026-07-17 Official Public Adjusted-NAV Source Discovery Cutpoint

- Status: **scheduler accepted** — official public source discovery execution is
  closed as a durable mainline handoff with discovery verdict
  **`CREDENTIAL_OR_LICENSE_REQUIRED`**.
- Qualifier (**required reading**): verdict covers **only the free public
  official/aggregator routes reviewed this round**; it does **not** claim that
  all free official routes everywhere are exhausted forever.
- Sealed packet (temp only; **not** copied into the repo):
  - root: `D:\tmp\adjusted_nav_source_discovery_20260717`
  - work scratch (outside package): `D:\tmp\adjusted_nav_source_discovery_20260717_work`
  - counts: `payload=47`, `control=2`, `total=49`
  - closure: `unmanifested=0`, `missing=0`, `mismatches=0`
  - `MANIFEST.json` SHA-256:
    `9b419f3603c1da53cd9fe8dcfcb1ce9e2040ad55acc71f2ad4ae31d7f73d36db`
  - validator: `$adjusted-nav-evidence` / `scripts/validate_packet.py` exit 0
- Scoped codes (**9**):
  - pilot: `012922`, `021842`
  - parent reference: `006373` (of `021842`)
  - frozen gaps: `026207`, `026247`, `026292`, `026439`, `026647`, `026704`
- Official public materials reviewed this round prove **identity** plus
  **unit_nav / acc_nav-style fields only** (e.g. 单位净值 / 累计净值 / `DWJZ` /
  `LJJZ` / `netValue` / `totalNetValue`). They do **not** prove `adjusted_nav`,
  复权单位净值, or total-return NAV semantics. `acc_nav` ≠ `adjusted_nav`.
- Remaining formal blockers (unchanged Gate surface):
  - Wind / Choice / iFinD adjusted field dictionary: **UNKNOWN** without login
  - `license/terms` for research storage / redistribution: unproven
  - point-in-time `visible_datetime` / publication timing: not established
  - historical revision / correction policy: not established
  - QDII FX / currency basis for an adjusted series: not established
  - adjusted coverage for the eight target codes: **0**
- Next entry (**confirmed**): licensed terminal login/export (field dictionary,
  terms, eight-code samples, publication/visible timing, SHA-256). Do **not**
  reopen by asking the user to invent another free-public assembly package.
- Tooling: `$adjusted-nav-evidence` skill + validator installed/accepted as a
  **process tool only** — not source evidence and not Gate authority.
- Non-claims retained: no source approval; no `ADMISSIBLE_FOR_SOURCE_REVIEW`
  promotion; no Gate unlock; no real credible backtest; no factor mining;
  no optimization; no shadow; no production.
- Eligibility / permissions remain fail-closed:
  `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, `production_allowed=false`.
- Mainline remains `paused_pending_reliable_review`.

## 2026-07-17 Vendor Access Path Discovery Cutpoint

- Status: **scheduler accepted** — the read-only official-page investigation is
  accepted as a durable mainline handoff; no source approval or product/Gate
  state changed.
- Scope: Wind, Choice, iFinD and official/legal operating-entity pages only;
  no application submission, email, telephone, installation, login, password,
  credential, cookie reuse, or login bypass.
- Frozen report package (temp only; not copied into the worktree):
  - root: `D:\tmp\vendor_access_path_discovery_20260717_final`
  - work scratch: `D:\tmp\vendor_access_path_discovery_20260717_work`
  - counts: `payload=27`, `control=2`, `total=29`, `unmanifested=0`,
    `missing=0`, `mismatches=0`
  - `MANIFEST.json` SHA-256:
    `19aa9e6ff6702879c224e71421f58d31a9f09e2e325c435586e619835b310eea`
  - validator exit 0; validator regression tests `4 passed`
- Public path result:
  - iFinD: official enterprise-user free 3-day trial is the lowest documented
    cash-cost path, but requires form fields, SMS verification, submission,
    and human contact/review. This does not mean the trial will be approved or
    include the target fields.
  - Choice: existing Eastmoney account can enter a login trial branch; the
    no-account branch submits authentication information and waits for review;
    public term and price are unknown.
  - Wind: WFT official “申请试用” form requires company/contact fields and
    email verification; public term and price are unknown.
- Mainline changed only in specificity: next human entry is now the iFinD
  official trial path first, with Choice/Wind as fallbacks. The field dictionary
  remains login-gated and `adjusted_nav` remains `UNKNOWN`.
- This cutpoint does not promote a source, admit a packet for source review,
  unlock any Gate, authorize production/shadow, or authorize factor mining or
  optimization. `acc_nav` remains distinct from `adjusted_nav`.

## 2026-07-17 Fixed acc_nav Quality-Score Window Comparability Cutpoint

- Verdict: **`WINDOW_COMPARABILITY_RISK_IDENTIFIED`**; status: **scheduler
  accepted**.
- The fixed `acc_nav_research_only` baseline remains mechanically reproducible,
  but the score cross-section has **`STRUCTURAL_COMPARABILITY_RISK`** under the
  current formula and observed windows.
- Across the 16 effective months, `012922` used `n=504`, `daily returns=503`,
  and `consistency intervals=25` in every month; it was always truncated to the
  504-point cap. `021842` used `n=125..425`, `daily returns=124..424`, and
  `consistency intervals=6..21`; it never reached the 504-point cap.
- Affected components: `ann_ret`, `ann_vol`, `max_dd`, `sharpe`, `calmar`, and
  `consistency`.
- 2025-02 Calmar comparison: `012922=1.5074` versus `021842=4.4424`.
  `021842` `max_dd` changed as its observed history grew:
  `-7.4906% -> -14.3154% -> -22.3236%`. Early Calmar may therefore be
  mechanically raised by the smaller observed drawdown denominator in the short
  history; this is not a proven causal explanation or an alternative ranking
  conclusion.
- Under this audit's constraints, the counterfactual ranking effect of a common
  window cannot be quantified. No common start date, alternative ranking,
  parameter scan, formula change, window change, weight change, or fund-pool
  change was performed.
- The baseline is suitable for mechanical reproduction and research diagnostics
  only. Selection frequency, margins, and returns are not stable alpha evidence,
  investment advice, or a deployable advantage.
- Gate, permissions, and `adjusted_nav` state remain unchanged: no source
  approval, no Gate unlock, `gate_unlock=false`, and
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, `production_allowed=false`.

## 2026-07-17 Fixed Baseline Scoring-Window Metadata Contract Cutpoint

- Status: **scheduler accepted**. The accepted change is limited to
  `scripts/research_acc_nav_selection_baseline.py` and
  `tests/test_research_acc_nav_selection_baseline.py`; it makes the already
  accepted structural window-comparability risk directly inspectable in the
  fixed baseline JSON output.
- Each effective monthly row derives and exposes four fields from the actual
  score cutoff window:
  - `score_observation_counts`
  - `score_window_start_dates`
  - `score_window_end_dates`
  - `score_window_truncated_at_504`
- The top-level contract exposes
  `score_window_comparability_status=STRUCTURAL_COMPARABILITY_RISK` and
  `score_window_comparability_established=false`; unequal history lengths and
  coverage intervals remain an established structural comparability risk, not
  a corrected or normalized ranking.
- Concrete first effective month: for 2025-02, `012922` has 504 scoring
  observations and is truncated at the cap, while `021842` has 125 observations
  and is not truncated (`504 vs 125`, `true vs false`).
- Behavioral preservation was independently confirmed against the prior
  `HEAD`: all 16 effective-month scores, selections, monthly returns, costs,
  turnover, compound outputs, and empty-month reasons are unchanged. The
  scoring function, weights, minimum 120 observations, 504-observation cap,
  fixed two-business-day cutoff, fund universe, and return basis are unchanged.
- Acceptance evidence: focused test file **37 passed**; two fixed
  `python -B scripts/research_acc_nav_selection_baseline.py --json` runs exited
  0, each produced **25,699 bytes**, and were byte-identical. `data/**` and
  `results/**` metadata remained unchanged, and target `git diff --check`
  passed.
- This contract is diagnostic disclosure only. It does not provide an
  alternative ranking, establish stable alpha, constitute investment advice,
  authorize tuning or factor mining, authorize shadow or production use,
  approve `adjusted_nav`, or unlock any Gate. The existing fail-closed Gate and
  permission flags remain unchanged.

## 2026-07-16 Adjusted-NAV Evidence Audit Cutpoint

- **Scheduler accepted:** the local adjusted-NAV evidence audit is finalized
  with verdict **NOT_READY**; the adjusted-NAV evidence packet remains
  `NOT_READY`.
- Formal evidence package blockers:
  - `license/terms` are not proven.
  - Adjusted-NAV fields or transformation semantics are not proven.
  - Point-in-time `visible_datetime` is not established.
  - Frozen-universe and source evidence coverage is incomplete.
- Local evidence inventory: `adjusted_nav=0`; `acc_nav=3`;
  `unit-only=1977`; **6 frozen-universe codes are missing**.
- `acc_nav` does not equal `adjusted_nav`; existing AkShare/Tushare candidate
  information is insufficient to relieve the Gate or approve a source.
- The only next mainline entry is a user-provided offline, frozen evidence
  packet carrying source identity, license/terms, field dictionary, QDII
  timing, samples, and SHA-256. Packet admission/source approval review can
  begin only after that packet is provided.
- No eligibility or production state changes: `adjusted_nav_complete_count=0`,
  `acc_nav_complete_count=3`, `BACKTEST_CREDIBILITY_BLOCKED`,
  `gate_unlock=false`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`; the adjusted-NAV mainline remains
  `paused_pending_reliable_review`.
- No source approval, Gate unlock, real credible backtest, shadow, production,
  factor mining, or optimization is claimed or authorized by this cutpoint.

## 2026-07-16 Remote-Sync Closure Cutpoint

- Status: **scheduler accepted** — the ordinary fast-forward remote sync is
  closed for the accepted degraded research chain.
- Push range: `2445c5a..7b890e1` (ordinary fast-forward push).
- Commits in the pushed range:
  - `c8f87fe` — accepted degraded `acc_nav_research_only` selection baseline;
  - `9216ecf` — accepted memory for the degraded baseline;
  - `7b890e1` (`7b890e1051a14436df6839feaea5231929effaa9`) — accepted
    gate_unlock fail-closed fix.
- Confirmed sync result: `HEAD = origin/master = remote master = 7b890e1`;
  ahead/behind = **0 / 0**.
- No force push, no deploy, and no Gate unlock. Research boundaries remain
  unchanged: `adjusted_nav` mainline
  `paused_pending_reliable_review`; `acc_nav_research_only` remains a degraded
  research diagnostic; `BACKTEST_CREDIBILITY_BLOCKED`;
  `eligible_for_production_backtest=false`; `factor_mining_allowed=false`;
  `optimization_allowed=false`; `shadow_allowed=false`;
  `production_allowed=false`; `gate_unlock=false`.
- This closure supersedes the synchronization-pending wording in the related
  2026-07-15 cutpoints below. Those pre-sync statements remain historical only;
  they are not current work items. This docs-only reconciliation does not
  predeclare its own future commit hash.


## 2026-07-15 — gate_unlock fail-closed contract fix (historical pre-sync acceptance)

- Historical status: accepted locally by the scheduler before the
  2026-07-16 remote-sync closure; the then-local/not-pushed state is superseded
  by the closure cutpoint above. The fix is now accepted+pushed at
  `7b890e1051a14436df6839feaea5231929effaa9`.

- **defect:** independent reproducibility audit found baseline did not require
  `gate_unlock` and hard-coded unlock=False after eligibility validation,
  violating exact Gate/permission match and missing-field fail-closed.
- **fix:** in `scripts/research_acc_nav_selection_baseline.py` only — require
  exact boolean `gate_unlock=False`; default builder adapter fills missing
  field from Gate/permission derivation without overwrite; snapshot/result use
  verified summary value. Tests and fixture updated accordingly.
- **non-actions at the pre-sync acceptance cutpoint:** no eligibility public API
  change; no Gate mutation; push had not yet occurred.
- **scheduler independent acceptance evidence:** focused **34 passed**; legacy
  **12 passed**; three-file `py_compile` passed; four-file `git diff --check`
  passed; executor project suite under `tests/`: **681 passed, 1 skipped, 14
  warnings, 45 subtests**; the named 10-file related eligibility/NAV/manifest/
  credibility suite **141 passed**; two fixed-input smoke runs had exit `0`,
  identical stdout, and no `data/**` / `results/**` metadata changes.
- **acceptance boundary at that time:** scheduler acceptance did not yet mean
  deploy, Gate unlock, adjusted NAV approval, credible real backtest, or
  production authorization. The later remote-sync closure supersedes only the
  then-local/not-pushed status; all other non-claims remain.
- **raw-root diagnostic (non-gating):** bare-root `python -m pytest -q` also
  discovers ignored `_libs/` vendor tests and non-project `scripts/*_test.py`;
  its non-zero collection/cleanup result is outside the project test contract
  and does not block this fix. The formal project test boundary is `tests/`,
  which passed in full (**681 passed, 1 skipped, 45 subtests**).

## 2026-07-15 — degraded acc_nav selection baseline (historical pre-sync acceptance)

- **confirmed:** user authorized temporary use of the existing research-only
  degraded channel while reliable adjusted NAV is unavailable.
- **confirmed:** this is not adjusted-NAV/source approval and does not change
  Gate or the four permission flags.
- **confirmed:** fixed pilot contract locked in
  `scripts/research_acc_nav_selection_baseline.py` with stdout-only runner and
  focused tests in `tests/test_research_acc_nav_selection_baseline.py`.
- **verified:** `build_eligibility_summary` /
  `python scripts/check_backtest_eligibility.py` path reports
  `RESEARCH_BACKTEST_ELIGIBLE`, research=true, production=false,
  `BACKTEST_CREDIBILITY_BLOCKED`, permissions all false,
  `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3`.
- **verified smoke (diagnostic only):** default 012922+021842, 2025-01..2026-05,
  top_k=1, cost_bps=20, lag=2bd; decision_month_count=17, effective=16;
  empty month 2025-01 missing_score_codes=['021842']; basis counts
  acc_nav_research_only=2; no data/results writes.
- **contract hardening (amend of 33006c1):** strict eligibility (status/gate/
  exact bool permissions; no overwrite), fixed CLI (no --funds/date/top-k/cost),
  full scoped-universe required each month, manifest path+sha256 binding only.
- **accepted locally at this historical cutpoint:** independent orchestrator
  review accepted commit
  `c8f87feeddbe25854a43d6ea0154bbe01f1ee13d` after reproducing the contract
  checks, focused/related suites, fixed-input exception tests, and stdout-only
  smoke. Parent remains `2445c5a3a94e70af2d95dd5906591da2b16f0a45`.
- **verified independently:** focused **27 passed**; related **81 passed**;
  fixed-input exception subset **6 passed**; unsafe Gate/permission probes all
  rejected; `py_compile` / diff-check pass; smoke caused zero `data/**` or
  `results/**` file metadata changes.
- **historical pre-sync state (superseded by the 2026-07-16 Remote-Sync Closure
  Cutpoint):** accepted code tip `c8f87fe` was local and not pushed at this
  cutpoint. It is now accepted+pushed in the ordinary fast-forward range
  `2445c5a..7b890e1`; no deploy is authorized.
- **blocked / paused:** adjusted NAV mainline remains
  `paused_pending_reliable_review`.

## 2026-07-15 Factor Cache Remote Sync Closure Cutpoint

- Status: **confirmed** for ordinary fast-forward remote sync of the accepted
  factor-cache chain. Docs-only memory note; no code change in this cutpoint’s
  later reconciliation commit. Read exact current Git tip from Git after any
  subsequent docs commits.
- Push range: `f837b8c3dffd519f8d83dd7720af2974040e28d3` →
  `48cdf57fe0eb70f832da64384235ea4cd63f118f`
  (`git push origin HEAD:master`; non-force).
- Commits in range (both scheduler-accepted before push):
  1. `8ee1ac11da0e2ec24c33568cf8277ec57145c1e9` —
     `fix(backtest): require factor cache availability metadata`
     (five-file code tip);
  2. `48cdf57fe0eb70f832da64384235ea4cd63f118f` —
     `docs(memory): record accepted factor-cache chronology guardrail`
     (docs-only acceptance memory).
- Sync-complete tips (verified):
  - local HEAD = `48cdf57fe0eb70f832da64384235ea4cd63f118f`
  - `origin/master` = `48cdf57fe0eb70f832da64384235ea4cd63f118f`
  - remote `refs/heads/master` = `48cdf57fe0eb70f832da64384235ea4cd63f118f`
  - ahead/behind = **0 / 0**
- Non-actions during sync: no force push, pull, merge, rebase, amend, or reset;
  no deploy; no Gate unlock; no real backtest; no data fetch/backfill/pipeline/
  optimization/production; no worktree dirt cleanup.
- Boundaries unchanged after sync:
  `RESEARCH_BACKTEST_ELIGIBLE`; `eligible_for_production_backtest=false`;
  `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`; real
  factor/NAV publication evidence still absent; unified credible/production
  backtest still **NOT READY**. Accepted/pushed ≠ deploy / Gate unlock /
  real-backtest authorization.
- Next action: wait for explicit user choice/authorization of a subsequent
  evidence-completion task if any. Do not re-request push for `8ee1ac1` /
  `48cdf57`.

## 2026-07-15 Factor Cache Chronology Guardrail Acceptance Memory Reconciliation Cutpoint

- Status: **confirmed** historically for docs-only acceptance memory at
  `48cdf57fe0eb70f832da64384235ea4cd63f118f` after scheduler **accepted**
  `8ee1ac1` (independent review **PASS**). That docs tip is now **accepted +
  pushed** as part of the ordinary fast-forward remote sync of
  `f837b8c..48cdf57` (see Remote Sync Closure cutpoint below). Pre-sync
  “ahead 2 / unpushed” wording that appeared in earlier drafts of this section
  is **historical only** and is superseded by the sync closure.
- Facts recorded at acceptance reconciliation time (still durable for audit):
  - accepted code tip = `8ee1ac11da0e2ec24c33568cf8277ec57145c1e9`
  - parent of accepted code tip = `f837b8c3dffd519f8d83dd7720af2974040e28d3`
  - acceptance memory commit = `48cdf57fe0eb70f832da64384235ea4cd63f118f`
  - independent review verdict = **PASS**
  - focused tests = **23 passed**; related = **107 passed**
  - `py_compile` on the **four Python paths** in the accepted five-file code
    tip; five-file `git diff --check`; independent probe = pass
- Non-claims retained: `RESEARCH_BACKTEST_ELIGIBLE`; production=false;
  `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`; real
  factor/NAV publication evidence absent; unified credible/production backtest
  **NOT READY**. Accepted/pushed ≠ Gate unlock or real-backtest authorization.

## 2026-07-15 Factor Cache Chronology Guardrail Cutpoint

- Status: **accepted** (scheduler formal acceptance after independent review
  **PASS**). Accepted commit:
  `8ee1ac11da0e2ec24c33568cf8277ec57145c1e9`
  (`fix(backtest): require factor cache availability metadata`).
  Parent remains `f837b8c3dffd519f8d83dd7720af2974040e28d3`
  (`fix(backtest): enforce holdings availability as of decision date`,
  accepted+pushed). Code tip `8ee1ac1` and acceptance-memory tip `48cdf57` are
  now **accepted + pushed** via ordinary fast-forward remote sync of
  `f837b8c..48cdf57` (see Remote Sync Closure cutpoint). Pre-sync “ahead 2 /
  not pushed” wording is historical only. **Not deployed.**
- Historical executor handoff (superseded by the acceptance above, retained for
  audit only): the implementation tip was previously recorded as **finalized /
  pending scheduler acceptance** by the execution agent; that pending state is
  no longer current. Acceptance was assigned only by the independent acceptance
  agent / scheduler, not by the executor.
- Scope (exactly five paths when committed):
  - `core/factor_cache.py` — read-only `get_factor_metadata`; builder marks
    `chronology_status=not_established` without inventing publication/available
    dates; metadata still stored in existing index JSON only.
  - `core/backtest/data.py` — snapshot chronology resolve/visibility helpers;
    fail-closed `cache_weighted_scores` requiring every requested factor to have
    a qualified snapshot and selecting the latest qualified one.
  - `core/backtest/select.py` — drop `9999-12-31` as_of sentinel; retain
    research-only real-time NAV fallback when cache returns None.
  - `tests/test_backtest_factor_cache_as_of.py` — synthetic regression suite.
  - `docs/project_memory.md` — this cutpoint + current snapshot.
- Contract enforced:
  - `panel_key == valuation_date`;
  - `valuation_date <= publication_date <= available_date <= computation_date <= as_of`;
  - missing/NaT/bad chronology/tz awareness mismatch/future dates fail closed;
  - no derivation from panel key / built_at / mtime / filename / build time;
  - opaque or partial requested factors → whole score None;
  - only finite per-code full requested-factor intersection is scored
    (`math.isfinite` on values, weights, and final scores; NaN/+inf/-inf/invalid
    strings treated as missing; non-finite weight → whole None);
  - old `get()` / `get_all()` research reads preserved.
- Verification evidence recorded at acceptance (independent agent + executor;
  basetemp only under `D:\tmp`):
  - independent review verdict: **PASS**;
  - focused `tests/test_backtest_factor_cache_as_of.py` → **23 passed**;
  - related holdings/regime/credibility/eligibility → **107 passed**;
  - `python -m py_compile` on the **four Python paths** in the accepted
    five-file code tip → pass;
  - five-file `git diff --check` on the accepted code tip → pass;
  - independent in-process probe (finite helper, chronology visibility, opaque
    metadata reject, `get`/`get_all` research path) → pass;
  - executor full suite (historical, 4 batches under `D:\tmp`) had been
    **639 passed, 1 skipped, 45 subtests** prior to acceptance; not re-run in
    this memory-only reconciliation.
- Gate / readiness surface **unchanged** after acceptance:
  `RESEARCH_BACKTEST_ELIGIBLE`, `eligible_for_production_backtest=false`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `adjusted_nav_complete_count=0`. Real
  factor/NAV publication evidence still absent; unified credible/production
  backtest still **NOT READY**. Acceptance is **not** Gate unlock and **not**
  real-backtest authorization.
- Explicit non-claims:
  - real factor/NAV publication evidence still absent;
  - `RESEARCH_BACKTEST_ELIGIBLE` research-only scope unchanged;
  - `eligible_for_production_backtest=false`;
  - `gate_status=BACKTEST_CREDIBILITY_BLOCKED`;
  - `adjusted_nav_complete_count=0`;
  - credible/production backtest still **NOT READY**.
- Explicit non-actions: no push; no deploy; no Gate unlock; no real backtest;
  no rewrite of live `data/factor/cache`; no `data/**` or `results/**` writes
  from this remediation.

## 2026-07-15 Holdings Availability As-Of Remediation Cutpoint

- Status: **accepted + pushed** at `f837b8c3dffd519f8d83dd7720af2974040e28d3`
  (was finalized by executor; scheduler acceptance completed).
  Historical body retained for audit; no further Gate unlock or production claim.
- Parent (pre-commit): `e2dd70897b85e2f3dcd0df35464cf82ed42e17f3`
  (`fix(backtest): clip market regime inputs as of decision date`). Exact
  commit hash is read from Git after commit; not invented here.
- Title (fixed): `fix(backtest): enforce holdings availability as of decision date`
- Files (exactly six):
  - `core/backtest/data.py`
  - `core/backtest/engine.py`
  - `core/backtest/select.py`
  - `scripts/pipeline.py`
  - `tests/test_backtest_holdings_as_of.py`
  - `docs/project_memory.md`
- Completed behavior:
  - fail-closed `filter_holdings_as_of` chronology gate;
  - no filename-derived publication/available dates;
  - latest visible report period per fund;
  - modular engine shared previous month-end as_of for load/select/display;
  - pipeline monthly `visible_holdings` at `signal_end` shared by
    sector_map/selection/top_holdings;
  - undated static holdings excluded from historical holdings matching;
  - tz-aware/naive mismatch and mixed awareness fail closed without TypeError.
- Three-layer readiness after this remediation (unchanged product posture):
  - bounded research-only guardrails: READY
  - unified credible real backtest: NOT READY
  - production backtest/trading: NOT READY
- Remaining open blockers:
  - factor-cache date semantics
  - real source/checksum/ledger/benchmark/QDII evidence chain
  - adjusted-NAV source/coverage
  - real dated holdings source/disclosure evidence (guardrail is synthetic only)
- Closed engineering residual (modular + pipeline both closed):
  - holdings publication/available-date historical look-ahead code path
- Verification evidence:
  - focused: **20 passed** (`tests/test_backtest_holdings_as_of.py`)
  - related: **96 passed**
  - full: **605 passed, 1 skipped, 14 warnings, 45 subtests**
  - `py_compile` on five Python files: pass
  - `git diff --check` on staged six files: pass
- Explicit non-actions: no push; no deploy; no Gate unlock; no real backtest;
  no promotion of return/Sharpe/drawdown/XIRR/production conclusions; no
  staging of dirty scripts/tools or data/results outside the six-file set.

## 2026-07-15 Market Regime As-Of Lookahead Remediation Cutpoint

- Status: **`finalized`** for executor delivery; market-regime as-of remediation
  **accepted by scheduler** for the five-file commit scope. No push, deploy,
  Gate unlock, or production claim.
- Parent (pre-commit): `9380d3de432fdca67aa572d70805ecf63ceb2e8a`
  (`docs: record backtest framework readiness`). Exact commit hash is read from
  Git after commit; not invented here.
- Title (fixed): `fix(backtest): clip market regime inputs as of decision date`
- Files (exactly five):
  - `core/backtest/engine.py`
  - `core/backtest/position.py`
  - `scripts/pipeline.py`
  - `tests/test_backtest_regime_as_of.py`
  - `docs/project_memory.md`
- Completed behavior:
  - pipeline position and metadata regime share one `signal_end`-clipped market
    slice;
  - modular engine injects previous month-end `as_of` into position fns;
  - `as_of` / `decision_date` are engine-reserved and not overridable by future
    caller kwargs;
  - RangeIndex / numeric index fail closed;
  - timezone-aware comparisons do not crash;
  - duplicate-date fund series fail-closed excluded.
- Three-layer readiness after acceptance (unchanged product posture):
  - bounded research-only guardrails: READY
  - unified credible real backtest: NOT READY
  - production backtest/trading: NOT READY
- Remaining blockers (still open):
  - holdings publication/available date
  - factor-cache date semantics
  - real source/checksum/ledger/benchmark/QDII evidence chain
  - adjusted-NAV source/coverage
- Closed residuals:
  - pipeline full `market_nav` not clipped by `signal_end`
  - modular `apply_regime` full `market_index` without decision-date
- Verification evidence:
  - focused: **29 passed** (`tests/test_backtest_regime_as_of.py`)
  - full: **585 passed, 1 skipped, 12 warnings, 45 subtests**
  - `py_compile` on the four Python files: pass
  - `git diff --check` on staged five files: pass
  - memory mainline first-5000 legacy/410/Gate invariants: pass
- Explicit non-actions: no push; no deploy; no Gate unlock; no real backtest;
  no promotion of return/Sharpe/drawdown/XIRR/production conclusions; no
  staging of dirty scripts/tools or data/results outside the five-file set.

## 2026-07-15 Backtest Framework Readiness Reassessment Cutpoint

- Status: **`verified`** for a memory-only assessment; no framework code, data,
  results, Gate, or permission flag changed by this task.
- Verdict: bounded research-only guardrails are usable under explicit checker
  constraints; the unified credible-real and production backtest framework is
  **not ready**.
- Three-layer readiness:
  - bounded research-only guardrails: READY
  - unified credible real backtest: NOT READY
  - production backtest/trading: NOT READY
- Explicit conclusion: 回测基础设施和拒绝机制基本成型，但统一可信回测框架尚未完成；
  不得推广任何真实收益、Sharpe、回撤、XIRR 或生产结论。
- Current checker (exit 0, cited not re-run in this memory-only closeout):
  `RESEARCH_BACKTEST_ELIGIBLE` / `eligible_for_production_backtest=false` /
  `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`; 3 acc-NAV
  research-only; 127 in-universe unit-only; 1,850 out-of-universe legacy rows;
  6 missing universe NAV; mining/optimization/shadow/production all false.
- Confirmed engineering residuals: unclipped full-series market-regime inputs
  in pipeline/modular paths, holdings publication visibility, factor-panel date
  semantics, and absence of a real source/checksum/ledger/benchmark/QDII timing
  evidence chain.
- Final test evidence after restoring the Current Snapshot 5000-character
  legacy/gate invariant:
  - targeted:
    `python -m pytest -q tests/test_legacy_ic_backtest_routes.py::test_readiness_and_memory_mainline --basetemp D:\\tmp\\pytest_memory_invariant_executor`
    → **1 passed**
  - full:
    `python -m pytest -q tests --basetemp D:\\tmp\\pytest_backtest_readiness_executor`
    → **556 passed, 1 skipped, 11 warnings, 45 subtests**
- No real backtest was run. No commit/push/deploy. No current return, Sharpe,
  drawdown, XIRR, alpha, factor ranking, or parameter choice is promoted by
  this assessment.

## 2026-07-15 Remote Sync Closure Cutpoint

- Status: `confirmed` — remote sync for the adjusted-NAV content-review docs
  closeout chain is closed at pre-memory tip
  `288e70287adf1c9f094736e5fa6031edcaf50c2c`.
- Pushed and accepted commits:
  - `3d9c042502a3d130bfa7a4a044d551a4d3da1187`
    (`docs: close official adjusted NAV content review`)
  - `288e70287adf1c9f094736e5fa6031edcaf50c2c`
    (`docs: reconcile gate and evidence closeout state`)
- Pre-this-memory-commit refs: HEAD = origin/master = remote master =
  `288e702`; ahead/behind = 0/0.
- Meaning: docs closeout + state rebaseline are on remote. Still **not**
  deployed; still **not** source approval, packet admission, NAV backfill, or
  Gate unlock.
- Supersedes current-state claims that local commits were still waiting for
  push, or that HEAD/origin remained on `d65ca7d` / ahead 1–2.
- Historical cutpoints below retain as-of wording.
- This memory commit's own hash is not written here; read it from Git after
  commit/push.

## 2026-07-15 Official Adjusted NAV Content Review Docs Closeout Local Commit Cutpoint

- Status: `confirmed` — local docs-only commit accepted by scheduler; **not**
  pushed; **not** deployed.
- Commit: `3d9c042502a3d130bfa7a4a044d551a4d3da1187`
- Parent: `d65ca7d2ab855a5f3b3b2d1400ee337819a8e9ef`
- Title: `docs: close official adjusted NAV content review`
- Files (exactly six): adjusted_nav_source_contract, human_review_packet,
  packet README, evidence_gap_log, official_source_terms_schema_document_content_review,
  packet_index.
- Verification evidence (scheduler / executor): staged set exactly six files;
  `git diff --check` pass; content keeps research-only vs production credibility
  separation; source approval false; `BACKTEST_CREDIBILITY_BLOCKED`; no Gate
  unlock / data fetch / production claim; post-commit six targets clean; branch
  was ahead 1 / behind 0 vs origin/master.
- Meaning: records completed official content-review documentation + consistency
  repair and research/credibility boundary wording. Does **not** approve a
  source, admit a real evidence packet, backfill NAV, clear credibility, or
  unlock Gate.
- Next action only: separate push authorization / sync decision for local
  commits beyond `d65ca7d`.

## 2026-07-15 Post-Push Mainline Memory Reconciliation Cutpoint

- Status: `confirmed` docs-only reconciliation after push of
  `d65ca7d2ab855a5f3b3b2d1400ee337819a8e9ef`.
- Facts reconciled: HEAD / origin/master / remote master aligned; ahead/behind
  0/0; title `fix(api): gate non-registry factor operations`; **pushed**,
  **not deployed**.
- Acceptance scope: scheduler accepted **only** non-registry quant REST Gate
  inventory + minimal fixes; **not** whole-API Gate closure; **not** deploy.
- Gate-protection mainline for this scoped work is **ended**. No new product
  mainline invented.
- Credibility Gate remains fail-closed; adjusted NAV source still unapproved
  (`adjusted_nav_complete_count=0`, `missing_universe_nav_codes=6`).
- Supersedes current-state claims that `d65ca7d` was unpushed or that next
  action was still "wait for push authorization". Historical cutpoints below
  retain their as-of wording.
- This cutpoint is docs-only: no commit/push/deploy from this reconciliation.

## 2026-07-15 Non-Registry Quant REST Gate Inventory Complete Cutpoint

- Status: `confirmed` for non-registry inventory + minimal `factor_combine` /
  `policy_backfill` gates + `ga_save` capability/FE alignment in a local commit;
  **not** pushed/deployed; **not** whole-API Gate closure.
- Mainline: `non_registry_quant_rest_gate_scope_inventory_complete`.
- Parent baseline: `d9beddaa1b72d64bb3b592eee750d7848795c330`.
- Gate order contract: for `ga_save` / `gp_register` / `factor_combine` /
  `policy_backfill`, formal Gate runs before write/register/expensive compute;
  blocked paths spy write/compute=0.
- Next action only: wait for separate push authorization, then end today's work.

## 2026-07-15 Task System Formal Gate Scope Closure Complete Cutpoint

- Status: `confirmed` for **TASK_REGISTRY gate closure** in a local commit;
  **not** pushed/deployed; **not** whole-API Gate closure.
- Mainline: `task_system_formal_gate_scope_closure_complete`.
- Parent baseline: `e5401694a07e1ea335ca766f213d1df915d70d3b`.
- All 12 registry task names restricted; seven new scopes vs parent as listed in
  Current Snapshot.
- Non-registry residuals retained (gp_ic_test, batch_ic_significance, ic/*
  eval routes, factor/combine, factor_cache/build*, ga_save UI pre-hint gap).
- Next action only: wait for separate push authorization.

## 2026-07-15 daily_signal Scope-Boundary Gate Closure Complete Cutpoint

- Status: `confirmed` for classification + minimal FORMAL_GATE_SCOPES closure in a
  local commit; **not** pushed/deployed.
- Mainline: `daily_signal_scope_boundary_gate_closure_complete`.
- Parent baseline: `3bfad668edbfb243bafdcbc26678f5e224a3efc5`.
- Classification: `mixed_signal_and_backtest` for `daily_signal` and homologous
  alias `daily_pipeline` (nested `strategies/daily_strategy.py`).
- Bypass gap closed for HTTP REST/WS task names `daily_signal` and
  `daily_pipeline`, plus `POST /api/daily_fetch/start` with `run_signal=true`.
- Direct CLI of scripts remains trusted-operator boundary (not HTTP Gate bypass);
  bare `daily_fetch` stays operational-only and unscoped.
- Next action only: wait for separate push authorization.

## 2026-07-15 Standalone Backtest Route Inventory Complete Cutpoint

- Status: `historical` for inventory tip
  `3bfad668edbfb243bafdcbc26678f5e224a3efc5`; live mainline is the
  daily_signal scope-boundary gate closure complete cutpoint above.
- Mainline at that tip: `legacy_standalone_backtest_route_inventory_complete`.
- Parent: `7f4ec360ee11f9c0924c4a6af6802c9936996e2a`.
- Bypass verdict limited to four `/api/backtest/*` launch POSTs and restricted
  task/WS scopes traced in inventory — not whole-task-system clearance.
- Next-round residual at that tip: `daily_signal` scope-boundary review (closed
  in the cutpoint above).

## 2026-07-15 Legacy Route Dead Impl Removal Complete Cutpoint

- Status: `historical` for dead-impl removal tip
  `7f4ec360ee11f9c0924c4a6af6802c9936996e2a`; live mainline is the standalone
  backtest inventory complete cutpoint above.
- Mainline at that tip: `legacy_ic_backtest_dead_impl_removal_complete`.
- Parent: `1d204685ed7c912aef1f5ff29b4f66c12947484b`.
- 410 tombstones retained; dead `_retired_impl_*` removed.
- Explicit non-actions: no push; no deploy; no Gate unlock.

## 2026-07-15 Legacy Route 410 Retirement Implemented Cutpoint

- Status: `historical` for the 410 tombstone introduction commit tip
  `1d204685ed7c912aef1f5ff29b4f66c12947484b`; live mainline is the dead-impl
  removal complete cutpoint above.
- Mainline at that tip: `legacy_ic_backtest_route_410_retirement_implemented`.
- Parent: `c8bcbfec51c4cd5e2f28d9ca5dccb8dc6f191174`.
- Silent-window waiver recorded; prior readiness was `EVIDENCE_UNAVAILABLE` /
  `NOT_READY` before waiver.
- Explicit non-actions: no push; no deploy; no Gate unlock; no successor/secondary
  route deletion; no physical delete of `_retired_impl_*`.

## 2026-07-14 Legacy Route Retirement Readiness Local Commit Cutpoint

- Status: `historical` for telemetry/readiness tip
  `c8bcbfec51c4cd5e2f28d9ca5dccb8dc6f191174`; superseded as live mainline by the
  410 retirement cutpoint above.
- Parent: `dbe451c756a50028763cf73b4d91ac17ea6716fc`.
- Verdict at that tip: `EVIDENCE_UNAVAILABLE` / `NOT_READY` (pre-waiver).
- Scope was four files: server telemetry helper, tests, readiness doc, memory.

## 2026-07-14 Legacy Route Retirement Readiness Assessment Cutpoint

- Status: `historical` for the pre-commit worktree assessment; superseded by the
  local-commit cutpoint above once the readiness commit lands.
- Baseline tip assessed: `dbe451c756a50028763cf73b4d91ac17ea6716fc`.
- Verdict: `EVIDENCE_UNAVAILABLE` / `NOT_READY`.

## 2026-07-14 Legacy IC/Backtest Route Inventory Local Commit Cutpoint

- Status: `confirmed` for local inventory commit; later push completed under
  separate authorization to tip `dbe451c756a50028763cf73b4d91ac17ea6716fc`.
  Live next action is retirement readiness, not another inventory commit.
- Parent before inventory commit: `6b4710c9b8218854be98f780fffa8c6d733d4421`.
- Four-file inventory commit content remains the baseline for route dispositions.

## 2026-07-14 Remote Sync Closure Cutpoint

- Status: `historical`. Source tip progressed beyond `6b4710c` to inventory tip
  `dbe451c` on `origin/master`. Do not re-read as the live mainline.

## 2026-07-14 Memory Protocol Adoption Cutpoint

- Status: `confirmed` for local docs-only adoption; push remains `pending`
  (not authorized).
- Mainline: `source_checkpoint_documented_local_pending_push_decision`.
- Checkpoint status: `CHECKPOINT_DOCUMENTED_LOCAL`; scheduler `accepted`.
- Files in this docs-only child commit (exactly two):
  - `docs/project_memory.md` — single project-memory entrypoint; records the
    accepted integration checkpoint and retained verification.
  - `docs/memory_protocol.md` — read/update protocol for durable handoffs; not a
    second state file.
- Parent of the docs-only commit: integration
  `ccb5639de24a3d0a49fabf1ea7cb9fe63c64a697` (tree
  `7b7b2757639d214f31ac0af9f66644babc45d4af`). The docs commit hash itself is
  not inlined here; obtain it from Git history after the commit lands.
- Expected branch state after docs commit: `master` ahead of `origin/master` by
  `7`. Next decision is push only.

## 2026-07-14 Integration Commit Cutpoint

- Status: `confirmed` for local integration commit; push remains `pending`
  (not authorized). The earlier visual-acceptance commit-pending state is
  completed by this cutpoint and must not be read as the current mainline.
- Mainline: `source_checkpoint_committed_pending_memory_docs_decision`.
- Checkpoint status: `CHECKPOINT_COMMITTED_LOCAL`; scheduler `accepted`.
- Commit: `ccb5639de24a3d0a49fabf1ea7cb9fe63c64a697`
  - parent: `cf64eb3e71d414ec45e60ce85c48ca7537cc6682`
  - tree: `7b7b2757639d214f31ac0af9f66644babc45d4af`
  - title: `feat: integrate research UI, formal gate, and factor analysis stack`
  - scope: `70` files, `+20788` / `-1262`
- Branch after commit: `master` ahead of `origin/master` by `6`; index empty vs HEAD.
- Verification carry-forward: full `483 passed, 1 skipped, 11 warnings, 45
  subtests`; focused frontend `13 passed`; Playwright 1440/1024/390 PASS; node
  and staged-diff checks passed pre-commit.
- Gate unchanged fail-closed (`BACKTEST_CREDIBILITY_BLOCKED`; mining /
  optimization / shadow / production / unlock all false).
- Not pushed. Memory docs (`project_memory.md` unstaged, `memory_protocol.md`
  untracked) intentionally excluded from the code commit; next decision is docs
  only.

## 2026-07-14 Visual Acceptance Cutpoint

- Status: `confirmed` for visual checkpoint acceptance; commit remains
  `pending` (not authorized).
- Mainline advanced to
  `source_checkpoint_visual_accepted_pending_commit_decision`; checkpoint
  status `CHECKPOINT_ACCEPTED_VISUAL`; scheduler `accepted`.
- Frozen identity: HEAD `cf64eb3e71d414ec45e60ce85c48ca7537cc6682`; staged
  files `70`; staged tree `7b7b2757639d214f31ac0af9f66644babc45d4af` (from prior
  `33f756b9a51c0e83d64f8d0dc21f166fcf9152c1` via empty-chart fix only on
  `api/static/app.js` and `tests/test_frontend_empty_chart_contract.py`).
- Verification: focused `13 passed`; full
  `483 passed, 1 skipped, 11 warnings, 45 subtests passed`;
  `node --check api/static/app.js` and `git diff --cached --check` passed.
- Browser residual closed: `MANUAL_DAYTIME_CHECK_PENDING` completed via
  authorized Playwright/Chromium headless substitute (in-app Browser Skill
  unavailable). Host report/screenshots under `D:\tmp\browser_qa_20260714_rerun\`
  are ephemeral host evidence, not repository products. Result PASS; only low
  KaTeX CDN font residual with fallback.
- Gate unchanged and fail-closed (`BACKTEST_CREDIBILITY_BLOCKED`; mining /
  optimization / shadow / production / unlock all false). No real restricted
  workload run. No commit, push, or refs update.

## 2026-07-13 Backend Finalization and Frontend Integration Handoff Cutpoint

- Cutpoint status is `confirmed` for backend finalization and `pending` for
  frontend integration and independent checkpoint acceptance.
- Frozen staged tree: `835a21ef2b0e4540ab9e88032325800f865fde9d`; staged file count:
  `66`.
- Full verification in both the current workspace and isolated staged tree:
  `465 passed, 1 skipped, 11 warnings, 45 subtests passed`. Focused NAV/WF/review
  verification: `68 passed, 5 warnings`. Compile/import, staged diff checks,
  and safety scanning passed.
- The checkpoint remains uncommitted. Frontend/backend integration has not
  entered the real repository. The frontend prototype is
  `D:\tmp\frontend_ux_proto_20260713` and is not in the staged tree.
- Formal Browser Skill visual acceptance is pending, and checkpoint acceptance
  is pending. The Gate remains fail-closed; no production or factor-mining
  permission was granted.
- Handoff residual risk: standalone IC/backtest legacy routes still need a
  separately authorized migration or explicit retirement review.

## 2026-07-13 Verification and Commit Scope Cutpoint

- Repair verification was repeated without changing, staging, reverting, or
  committing any code: `python -m pytest -q tests/test_review_fixes.py` passed
  `28`; `python -m pytest -q tests` passed `425 passed, 1 skipped, 45 subtests
  passed`; and `git diff --check` reported only existing CRLF conversion
  warnings.
- Commit-scope isolation was assessed and is pending confirmation, not blocked
  by tests. The late-starting-fund panel fix in `core/ic_engine.py` depends on
  vectorized NAV-factor helpers in the mixed, uncommitted
  `core/factor_utils.py`; the malformed-`is_real` fix depends on the untracked
  `core/extraction/` framework. Neither is safe to present as an independent
  partial-hunk commit relative to `HEAD`.
- No files are staged. Existing user source, data, results, logs, evidence
  packets, and unrelated worktree changes remain preserved. The formal
  credibility Gate is unchanged and remains fail-closed.

## 2026-07-13 Review Finding Remediation Cutpoint

- The review finding that a late-starting fund could enter a NAV factor panel
  before its own `min_nav` history was fixed. Factor and composite-panel writes
  now require each fund's finite NAV count to meet the configured threshold.
- The review finding that a malformed LLM `is_real` object could be truthy and
  enter the policy output was fixed. Only booleans and explicitly recognized
  boolean strings are accepted; all other types become `false`.
- The unused composite-factor `_safe` helper, which always returned zero, was
  removed rather than left as a future silent-failure path.
- Added regression coverage for late-starting fund exclusion and malformed
  `is_real` rejection. `tests/test_review_fixes.py` passed `28`; the project
  test contract `python -m pytest -q tests` passed `425 passed, 1 skipped, 45
  subtests passed`; `git diff --check` and targeted `py_compile` passed.
- The formal credibility Gate remains unchanged. Commit scope isolation is the
  next mainline action; no files have been staged.

## 2026-07-12 Independent Repair Review Cutpoint

- External old-credential deletion was confirmed by the user. The local project
  was separately scanned without reading `.env`; the direct credential-format
  occurrence was redacted from an untracked log and no remaining source-format
  matches were found.
- Independent review confirmed and repaired four defects before acceptance:
  flat Hurst inputs now use a finite default; a missing interior monthly point
  no longer suppresses an observed drawdown; incompatible cache axes now reject
  incremental builds rather than preserving partial old panels; and GP cache
  axis validation now occurs before any factor file write.
- Verification passed: `python -m pytest -q tests` reported `423 passed, 1
  skipped, 45 subtests passed`; `tests/test_review_fixes.py` reported `26
  passed`; `git diff --check` and targeted `py_compile` passed.
- A repo-root pytest invocation collected vendored `_libs` tests and failed on
  their missing optional `nose_parameterized` dependency. That is outside the
  project test contract and does not affect the `tests/` result above.
- Review status is `REVIEW_PASSED_PENDING_SCOPE_ISOLATION`. The worktree still
  contains unrelated source, document, data, and result changes, so no commit
  has been staged. The formal credibility Gate is unchanged.

## 2026-07-12 Repair Verification Cutpoint

- Corrected the focused test contract: a true zero-Spearman sample, approximate
  float comparison, standard-sector validation, a price-moving staggered-start
  cash case, and source-only credential scanning that does not read `.env`.
- `scripts/ic_all_sources.py` now treats calculation failures as invalid rather
  than real zero IC, filters non-finite observations, compounds monthly returns,
  aligns each month-end market factor with the next month's return, and does not
  attach a fake panel IC to time-series factors.
- Provider-specific keys now route through `OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`, and `DEEPSEEK_API_KEY`; the active provider may still use
  `LLM_API_KEY` as its generic fallback. Weekly and monthly news reports now use
  the same provider-aware model resolver as item analysis.
- Added focused checks for market-factor chronology, zero-versus-invalid IC,
  provider-specific key selection, and the per-factor cache/API status contract.
- Verification passed: focused repair set `26 passed`; expanded acceptance set
  `87 passed, 1 skipped`; full suite `411 passed, 1 skipped, 45 subtests passed`;
  `git diff --check` clean; actual eligibility stayed research-only and
  production/Gate flags stayed blocked/false.
- No commit or staging was performed because the worktree contains unrelated
  changes and independent review plus external credential-rotation confirmation
  remain pending.

## 2026-07-12 Research-Only Policy Boundary

- The current policy separates execution scope from credibility. Existing local
  inputs may be used for a bounded internal research-only calculation when the
  eligibility checker returns `RESEARCH_BACKTEST_ELIGIBLE` and every input row
  is explicitly marked with `research_only=true` and a recognized NAV/return
  basis. Local presence is not treated as proof of source permission,
  retention rights, or redistribution rights; R-02 remains `not_established`.
- `RESEARCH_BACKTEST_ELIGIBLE` does not approve AkShare, local libraries, an
  adjusted NAV source, or a credible total-return basis. The credibility state
  remains `BACKTEST_CREDIBILITY_BLOCKED`, `adjusted_nav_source_approved=false`,
  and all factor/optimization/shadow/production flags remain false.
- Research-only scope must state fund/date coverage, NAV basis, missing-data
  handling, and `research_only=true`; missing or unit-only rows cannot be
  silently dropped. No network fetch, backfill, source approval, evidence
  retention, redistribution, factor mining, optimization, shadow, production,
  or new `data/**` / `results/**` write is authorized by this boundary.
- The next mainline implementation step is a separately scoped local
  research-only calculation or read-only checker work. It must not be called a
  credible, production-grade, or approved backtest and cannot clear any
  existing source or Gate blocker.
- The 2026-07-12 read-only default-input check returned
  `status=RESEARCH_BACKTEST_ELIGIBLE`, `eligible_for_research_backtest=true`,
  `eligible_for_production_backtest=false`, and
  `gate_status=BACKTEST_CREDIBILITY_BLOCKED`. The snapshot contains 1,986
  research-only rows, 3 complete positive `acc_nav` rows, 1,977 unit-only
  degraded rows, and 6 frozen-universe missing-NAV codes
  (`026207`, `026247`, `026292`, `026439`, `026647`, `026704`). This is an
  eligibility classification only; no strategy calculation or result artifact
  was run or written.

## 2026-07-12 PDF Skill Documentary Review Completion Cutpoint

- The browser PDF plugin remains unusable for text extraction, but this is no
  longer the project blocker. Under the user's explicit direction, the
  approved `pdf:pdf` skill read the fixed official PDF URLs as bounded
  in-memory streams with `pypdf`; no PDF was written to the repository, retained
  as an artifact, hashed, or added to an evidence packet.
- Parsed official materials were: `012922` contract (119 pages), updated
  prospectus, C-RMB product summary, custody agreement; `021842` contract (91
  pages), updated prospectus, C-RMB product summary, C-class amendment notice,
  and 2026 overseas-holiday notice.
- Established documentary clauses include: class-specific NAV identity and
  cumulative NAV disclosure; RMB/USD class relationship and FX conversion;
  shared investment and FX-conversion cost treatment; QDII open-day and
  overseas-market closure rules; valuation/publication timing; cash
  distribution and reinvestment rules; class-conversion restrictions; document
  update cadence; valuation-error correction; `021842` C-class effective date
  `2024-07-25`; and dated 2026 holiday applicability for `021842`.
- Documentary status is now: `R-01=partial`, `R-02=not_established`,
  `R-03=partial`, `R-07=partial`, `R-08=partial`, `R-09=not_established`,
  `R-10=partial`, `R-12=partial`. The full page-level excerpts and URLs are in
  `docs/evidence_packets/akshare_adjusted_nav_candidate/official_source_terms_schema_document_content_review.md`.
- Remaining blockers are explicit method-specific automation/processing/
  retention rights; official machine-readable NAV/event schema and source
  behavior; historical `first_visible_datetime` and revision/as-of semantics;
  inception-to-cutoff completeness and authoritative no-event proof; and a
  computationally closed QDII FX anti-double-counting rule.
- No NAV/event interface, API, crawler, automated pagination, data/result write,
  packet assembly, source approval, backtest, Gate mutation, factor mining,
  optimization, shadow, or production flow occurred.
- Formal state is unchanged: `evidence_received=no`,
  `evidence_complete=no`, `REAL_SOURCE_PACKET_NOT_SUBMITTED`,
  `source_approval_status=not_approved`, `adjusted_nav_source_approved=false`,
  `BACKTEST_ELIGIBILITY_BLOCKED`, `BACKTEST_CREDIBILITY_BLOCKED`,
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, `production_allowed=false`, and `gate_unlock=false`.
- Next mainline action is limited to resolving the remaining documentary
  blockers or executing the separately recorded bounded research-only path.
  Do not collect NAV/events, retain evidence, approve a source, run a credible
  or production backtest, or unlock any downstream research/production flow.

## 2026-07-12 Official Content Review Resume Cutpoint

- Browser access is now working for the bounded official-source review. The
  resumed execution reached the fixed E Fund `012922`, Franklin Templeton
  Sealand `021842`, and CSRC `006373`/public-fund pages through the permitted
  browser boundary.
- The docs-only addendum is
  `docs/evidence_packets/akshare_adjusted_nav_candidate/official_source_terms_schema_document_content_review.md`.
  It records current page identity, visible NAV field labels, official
  disclosure-directory metadata, the CSRC legal declaration, and the remaining
  fail-closed gaps.
- The `012922` current contract PDF opened in the browser viewer and showed a
  119-page document, but the supported page DOM exposed no readable PDF text
  layer. No PDF body clause, source file, webpage copy, screenshot, hash, or
  evidence ID was retained through that browser-only path.
- At the user's direction, the approved `pdf:pdf` skill then read the fixed
  official PDF URLs as bounded in-memory streams using `pypdf`, without writing
  or retaining source files. It parsed the `012922` contract (119 pages),
  `021842` contract (91 pages), both updated prospectuses, both C-RMB product
  summaries, the `012922` custody agreement, the `021842` C-class amendment
  notice, and the 2026 overseas-holiday notice.
- The document review now establishes contract-level clauses for NAV identity,
  open-day/overseas-market timing, valuation/publication timing, RMB/USD class
  relationships, FX conversion relationships, distributions, conversion
  restrictions, document-update cadence, valuation-error correction, and the
  dated `021842` C-class effective date. It does not establish machine-readable
  schema behavior, historical first-visible, complete inception-to-cutoff
  coverage, authoritative no-event semantics, or method-specific
  automation/retention rights.
- The resumed review established browser reachability, partial source
  identity/field-label facts, and the document clauses recorded in the report.
  It did not establish automation/retention rights, official machine-readable
  schema semantics, historical first-visible/revision rules,
  completeness/no-event semantics, or computationally closed QDII FX treatment.
- No NAV/event interface, API, crawler, automated pagination, download,
  fallback network method, packet assembly, data/result write, source approval,
  backtest, or Gate mutation occurred.
- Formal state remains unchanged: `evidence_received=no`,
  `evidence_complete=no`, `REAL_SOURCE_PACKET_NOT_SUBMITTED`,
  `source_approval_status=not_approved`, `adjusted_nav_source_approved=false`,
  `BACKTEST_ELIGIBILITY_BLOCKED`, `BACKTEST_CREDIBILITY_BLOCKED`,
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, `production_allowed=false`, and `gate_unlock=false`.
- Next mainline action is limited to the remaining documentary blockers:
  explicit method-specific rights, official machine-readable schema and source
  behavior, historical visibility/revision semantics, completeness/no-event
  proof, and computationally closed QDII FX/anti-double-counting treatment.
  Do not proceed to source approval, evidence retention, NAV/event collection,
  backtest, factor research, optimization, shadow, or production flow.

## 2026-07-12 Superseded PDF Body Access Blocker Cutpoint

- The official `012922` contract PDF remains visible in the native browser PDF
  viewer, but its supported page DOM has no readable text layer. Standard PDF
  page-fragment navigation also failed to expose a usable text view, and the
  screenshot channel timed out during a second-page positioning attempt.
- An internal viewer-address workaround was rejected by the browser safety
  policy. No raw CDP route, alternate browser surface, download, network
  fetch, local PDF parser, or third-party conversion was attempted.
- At that cutpoint the remaining blocker was the permitted browser's PDF-body
  reading capability. Do not reinterpret that historical browser-plugin failure
  as a source-content finding.
- Runtime restoration checks found the current Desktop executable at
  Chromium version `150.0.7871.101`, installed WebView2 version
  `150.0.4078.65`, caller CLI `codex-cli 0.143.0`, and only
  `visibility`/`viewport` browser capabilities. A fresh PDF tab still
  had an empty DOM, zero observable page assets, and a screenshot timeout.
  This is not a stale-tab or old-install issue.
- This cutpoint was superseded later the same day when the user authorized the
  `pdf:pdf` skill path and the fixed official PDFs were read as bounded
  in-memory streams. Formal project state remains unchanged; source approval,
  evidence retention, NAV/event collection, backtest, factor research,
  optimization, shadow, and production remain prohibited.

## Tonight Pause - Browser Runtime Repair Cutpoint

- 2026-07-11 work is paused for the night. Do not continue the official
  content review, evidence retention, packet assembly, probe, source approval,
  backtest, factor research, optimization, shadow, or production flow tonight.
- The official content review remains unexecuted at the source-content level.
  Both the original attempt and a fresh-session retry failed before any
  JavaScript or external navigation with
  `codex/sandbox-state-meta: missing field sandboxPolicy`. No official URL or
  PDF body was opened, and no alternative network method was used.
- Runtime diagnosis confirmed a component mismatch: the `node_repl` binding
  points to Codex Desktop CLI `0.133.0`, while the current caller CLI is
  `0.143.0` and the observed sandbox command component is `0.144.1`. This is
  the current browser-runtime blocker; it is not a finding against E Fund,
  Franklin Templeton Sealand, CSRC, or their source content.
- The official Codex Desktop update flow has been started through
  `ChatGPT Installer.exe`, but the installer is still awaiting interactive
  completion. No updated Desktop component or successful browser verification
  has been confirmed. Do not describe the runtime as repaired yet.
- Global configuration was backed up outside the repository at
  `%USERPROFILE%\.codex\config.toml.pre-codex-desktop-update.20260711-230900.bak`.
  The original config was not modified during that step.
- A separate Microsoft Store cache issue was observed, but Store cache reset
  is not currently authorized and is not part of the next mainline action.
  The separate broken `ponytail-local` marketplace manifest is also not a
  proven cause of the browser failure and must not be changed as part of the
  mainline without a separate decision.
- Next-session resume order: finish the official Codex Desktop installer;
  restart only the affected Codex Desktop processes; verify compatible
  Desktop/CLI/`node_repl` components; require
  `nodeRepl.write("node-repl-ok")` to succeed; then verify Browser bootstrap
  and one bounded navigation to the `012922` official E Fund page. Only after
  those checks pass may the already authorized official terms/schema/document
  content review be re-invoked.
- Formal project state is unchanged: `evidence_received=no`,
  `evidence_complete=no`,
  `real_source_packet_status=REAL_SOURCE_PACKET_NOT_SUBMITTED`,
  `read_only_evidence_probe_eligible=false`,
  `source_approval_status=not_approved`,
  `adjusted_nav_source_approved=false`, `BACKTEST_ELIGIBILITY_BLOCKED`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`,
  `production_allowed=false`, and `gate_unlock=false`.

## Official Content Review Execution Cutpoint

- Authorization `AA-20260711-OFFICIAL-CONTENT-REVIEW-01` was executed within
  its fixed `official_source_terms_schema_document_content_review_only` scope.
  The docs-only report is
  `docs/evidence_packets/akshare_adjusted_nav_candidate/official_source_terms_schema_document_content_review.md`.
- The required browser runtime failed before external navigation because the
  restricted environment lacked required sandbox metadata. No official URL,
  webpage, document page, PDF body, terms page, schema/help page, or data
  interface was actually visited. The fixed intended E Fund, Franklin Templeton
  Sealand, and CSRC URLs are listed as `access_blocked` in the report.
- Consequently, terms/access/retention rights, schema/field/pagination/error/
  revision behavior, QDII chronology, historical `first_visible`, completeness,
  authoritative no-event semantics, document-level NAV/distribution/conversion
  clauses, and RMB FX/anti-double-count treatment are `not_established`.
  Pre-existing metadata identity mapping is only `partial`; `021842 -> 006373
  -> 2030-1040` is not extended to unread substantive clauses, and `012922`
  parent code remains `not_established`.
- Hard blockers remain browser access, explicit method-specific rights, official
  versioned schema and source behavior, historical visibility/revision
  semantics, complete coverage/no-event proof, QDII FX treatment, and all
  fixed-document substantive clauses. No fallback network method is authorized
  for this review. The next decision is whether to restore permitted browser
  access and issue a new bounded review invocation; no source-content retention
  or packet work follows from this report.
- This report is not frozen evidence. `evidence_received=no`,
  `evidence_complete=no`, and
  `real_source_packet_status=REAL_SOURCE_PACKET_NOT_SUBMITTED` are unchanged.
  Source approval remains `not_approved`,
  `adjusted_nav_source_approved=false`, both backtest states remain blocked,
  and `read_only_evidence_probe_eligible=false`.
- All Gate and allowed flags remain unchanged: `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`,
  `production_allowed=false`, and `gate_unlock=false`.

## Official Content Review Authorization Cutpoint

- Active authorization `AA-20260711-OFFICIAL-CONTENT-REVIEW-01` is recorded
  in `minimum_real_source_evidence_packet_official_content_review_authorization.md`.
  Its fixed scope is `official_source_terms_schema_document_content_review_only`.
  This round created the authorization record only; no online content review
  has been executed.
- A future separately invoked task may temporarily use public browser pages
  within the allowed Chinese CSRC disclosure platform, the official websites
  of 易方达基金 and 国海富兰克林基金, and lawful publisher pages directly linked by
  those official pages. It may read official HTML, terms, help, copyright and
  field explanations, and directly linked PDF body text solely to make a
  docs-only report. Search engines, aggregators, mirrors, third-party data
  providers, AkShare, Tushare, and local libraries remain inadmissible.
- Fixed objects are `012922` (易方达全球成长精选混合(QDII)人民币C), `021842`
  (国富全球科技互联混合(QDII)人民币C), and confirmed parent `006373` for
  `021842`. The parent-fund code for `012922` can be recorded only when
  official content explicitly supports it; no inference, additional fund, or
  batch/full-fund expansion is authorized.
- The future report may assess documentary prerequisites for R-01 through
  R-03, R-07 through R-10, and R-12: method-specific access and retention
  rights; schema/field/pagination/error/revision semantics; QDII chronology
  and historical `first_visible`; completeness and authoritative no-event
  semantics; FX and anti-double-count rules; and deterministic event-order
  inputs. Every conclusion must be `established`, `partial`, or
  `not_established`; missing or ambiguous support remains fail-closed.
- Expected output is docs-only: access/retention, schema/field/pagination/
  error/revision, and two-pilot applicability matrices; historical visibility,
  completeness/no-event, and FX findings; short necessary quotations with
  section/page, official URL, displayed date, observation time, and scope;
  plus remaining hard blockers and a fail-closed conclusion. It cannot mark a
  contract row passed or create an `evidence_id`.
- The authorization still prohibits saving/submitting source files, webpages,
  screenshots, complete text, frozen evidence, SHA-256, evidence repositories,
  data-interface calls, API/curl/crawler/batch collection, credentials or
  technical-limit bypass, packet/manifest/CSV/raw/normalized/candidate/pilot
  NAV artifacts, `data/**` or `results/**` writes, transform/checker/pytest/
  pipeline/backtest execution, approvals, and any mutation of
  `execution_score`, `buy_amount`, Gate, or allowed flags.
- Formal state is unchanged: `assembly_plan_approved=true`,
  `evidence_received=no`, `evidence_complete=no`,
  `REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
  `read_only_evidence_probe_eligible=false`; source approval remains
  `not_approved`, `adjusted_nav_source_approved=false`, both backtest states
  remain blocked, and `factor_mining_allowed`, `optimization_allowed`,
  `shadow_allowed`, `production_allowed`, and `gate_unlock` remain false.
  This authorization does not change the prior discovery-only assembly scope.

## Official Source Discovery Agent Workflow Cutpoint

- The `012922` / `021842` official-source discovery was performed by three
  agents, not by a collector script, crawler, batch downloader, NAV fetcher, or
  reusable software pipeline. Two agents independently inspected each fund's
  allowed official pages; a third agent designed the shared evidence layers and
  scale-out rules. The root agent reviewed, indexed, committed, and pushed the
  combined results.
- No script currently automates this discovery. Do not tell the user that a
  batch collector exists. A future script requires separate authorization for
  its actual access and retention method, then implementation review against
  the agent-verified pilot outputs.
- Added `official_source_agent_discovery_workflow.md` as the standard reusable
  method. The topology is two parallel fund-discovery agents plus one shared
  governance agent. Fund agents own separate output files and do not commit;
  the governance agent owns evidence layering, reuse, gap and scale-out logic;
  the root owns cross-checking, index/README/memory, staging, commits, and push.
- The fixed workflow commit is
  `0795333e27fc03412bdbde8c1b2eae0e5bcf8552` (`docs: add official source
  agent workflow`); it contains only the workflow, `packet_index.md`, and the
  packet `README.md`.
- Each run freezes exact codes, allowed official domains, allowed metadata
  fields, prohibited actions, and output paths before delegation. Unsupported
  mappings or semantics stay `not_established`; agents must not infer them from
  adjacent codes, names, page structure, publication dates, current empty
  lists, record counts, or third-party data.
- Evidence reuse is hierarchical: source/company/parent references are reused
  only for their exact claim, version, scope, and effective interval;
  share-class identity and event facts remain specific. For a future fund under
  an already-covered company/parent, dispatch a delta-only agent rather than
  repeating the full legal-document search.
- Efficiency rule: check the shared-layer report first, then choose exactly one
  of source/company discovery, parent/share-class delta discovery, or event-only
  discovery. Human review is reserved for ambiguous mappings, unusual FX,
  special clauses, and complex company actions.
- Quality gates require official citations for every mapping edge; page/record
  counts are not completeness; empty listings are not no-event proof; document
  titles are not verified document contents; publication dates are not
  historical first visibility; public access is not retention permission; and
  discovery metadata is not packet evidence.
- The workflow itself is process documentation and grants no new permission.
  Current authorization and formal blocked/false states remain unchanged.

## Official Source Metadata Discovery Deliverables Cutpoint

- Under authorization `AA-20260711-OFFICIAL-DISCOVERY-01`, three docs-only
  discovery deliverables are complete:
  `official_source_metadata_012922.md`,
  `official_source_metadata_021842.md`, and
  `official_source_shared_evidence_layers.md`.
- The fixed discovery-deliverables commit is
  `c26578727478799fe5970771b5e507fe4fee447a` (`docs: add two-pilot official
  source metadata`); it contains only
  the three discovery reports, `packet_index.md`, and the packet `README.md`.
- `012922` official E Fund metadata establishes the exact C RMB share-class
  identity, inception date, official discovery pages, and selected contract,
  prospectus, product-summary, and custody-agreement link metadata. Its
  parent-fund code and classification code remain `not_established`; neither
  was inferred.
- `021842` official Franklin Templeton Sealand and CSRC metadata establishes
  `021842 -> 006373 -> fundId 5717 -> classification 2030-1040`, plus selected
  official document-link metadata. Previously observed page/record counts and
  a current "no data" distribution listing are discovery context only, not NAV
  completeness or authoritative no-event evidence.
- The shared-layer report separates reusable data-source, fund-company, and
  parent-fund metadata from share-class and event-specific facts. It confirms
  that legal documents should not be collected again for every share class;
  reuse must still be claim-, version-, scope-, and effective-period-specific.
- Discovery-stage `metadata_reference_id` values are not packet `evidence_id`
  values. No webpage or PDF content was retained, no SHA-256 was produced for
  source content, no NAV/event interface was called, and no evidence was
  received.
- Shared blockers remain: explicit access/retention rights; official
  field/schema, pagination, revision, withdrawal, and error semantics;
  historical `first_visible_datetime`; inception-to-cutoff completeness;
  authoritative no-event semantics; FX basis; and frozen provenance.
- Formal state remains `ASSEMBLY_PLAN_APPROVED`,
  `assembly_plan_approved=true`, and `assembly_authorized=true` only within
  `official_source_metadata_discovery_only`; `evidence_received=no`,
  `evidence_complete=no`, `REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
  `read_only_evidence_probe_eligible=false`. Source approval and all
  Gate/allowed flags remain false/blocked.
- The next decision is whether to issue a separate bounded authorization for
  official source terms/schema/document-content review. Current authorization
  does not permit downloading/retaining content, inspecting PDF content,
  collecting NAV/events, creating packet artifacts, or running any validation,
  transform, test, pipeline, or backtest.

## Official Source Metadata Discovery Authorization Cutpoint

- Authorization `AA-20260711-OFFLINE-INTAKE-01` is withdrawn by
  `minimum_real_source_evidence_packet_assembly_authorization_withdrawal.md`.
  Withdrawal reason: 手工逐基金投递不可扩展，改为官方来源分层发现. No evidence
  was received or read, and no packet was created under the withdrawn
  authorization.
- Active authorization `AA-20260711-OFFICIAL-DISCOVERY-01` is recorded in
  `minimum_real_source_evidence_packet_official_source_discovery_authorization.md`.
  Its sole scope is `official_source_metadata_discovery_only` for pilots
  `012922` (易方达全球成长精选混合(QDII)人民币C) and `021842` (国富全球科技互联混合(QDII)人民币C),
  including parent fund `006373` for `021842`.
- The source boundary is limited to the 中国证监会资本市场统一信息披露平台, the
  official websites of 易方达基金 and 国海富兰克林基金, and legal-publisher pages
  directly referenced by those official sources. No aggregator, mirror,
  third-party provider, API, or local library is authorized.
- The active authorization permits public-page metadata discovery only: query
  the fixed codes and parent codes; record title, publication date, official
  URL, PDF URL, classification, and applicability; establish only
  official-evidence-supported `share_class_code -> parent_fund_code ->
  classification_code` mappings; distinguish data-source, fund-company,
  parent-fund, share-class, and event evidence; and record stated license,
  retention right, `first_visible`, authoritative no-event semantics, and
  completeness gaps.
- It does not permit downloading or retaining PDFs/webpage copies; NAV or
  corporate-action interface calls; bulk collection; `data/**` or `results/**`
  writes; packet/manifest/CSV/raw/normalized/candidate artifacts; transform,
  checker, pipeline, test, or backtest execution; inference of a missing
  license, retention, visibility, no-event, or completeness fact; source
  approval; or Gate unlock.
- `ASSEMBLY_PLAN_APPROVED` and `assembly_plan_approved=true` remain unchanged
  for plan commit `6f6c24af4478809dbbf71c88c5461e0da8ffe688` and blob
  `e6844901dcd9100459a2daf2861e76ca2d7c2840`. The current authorization state
  is `assembly_authorized=true` only within
  `official_source_metadata_discovery_only`.
- Formal state remains `evidence_received=no`, `evidence_complete=no`,
  `REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
  `read_only_evidence_probe_eligible=false`. Source approval remains
  `not_approved`; `BACKTEST_ELIGIBILITY_BLOCKED` and
  `BACKTEST_CREDIBILITY_BLOCKED` remain; `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`,
  `production_allowed=false`, and `gate_unlock=false`.
- Only next step: under the active authorization, automatically establish the
  two-pilot official-source metadata directory and shared evidence-layer
  report. Do not download materials or collect NAV.

## Superseded Bounded Offline Intake Authorization Cutpoint

- Historical authorization `AA-20260711-OFFLINE-INTAKE-01` was recorded in commit
  `8838ff6355493c53a3261f11169ec51ab5299732` (`docs: authorize bounded
  offline evidence intake`).
- Its former scope was `offline_intake_only` for pilot share classes `012922` and `021842`.
  The exact authorized input root is
  `D:\tmp\real_source_evidence_inbox\AA-20260711-OFFLINE-INTAKE-01`. The
  authorization expires at `2026-07-18T23:59:59+08:00` unless invalidated
  earlier.
- The authorization binds approved plan commit
  `6f6c24af4478809dbbf71c88c5461e0da8ffe688`, independent PASS review commit
  `b117b176e250b952aee0add4e97f2ba72ba8cc8c`, and formal closeout commit
  `1aca06767cbe4426ae1ebf56f578dd0af10ccf65`. The approved plan blob remains
  `e6844901dcd9100459a2daf2861e76ca2d7c2840`.
- The former `assembly_authorized=true` applied only to bounded receipt
  accounting for user-supplied offline materials under `offline_intake_only`.
  It is now withdrawn and grants no current permission.
- No evidence has been received, inspected, read, hashed, copied, or assembled.
  `evidence_received=no`, `evidence_complete=no`, the packet remains
  `REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
  `read_only_evidence_probe_eligible=false`.
- Source approval remains `not_approved`; no adjusted NAV source is approved;
  `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain;
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, `production_allowed=false`, and `gate_unlock=false`.
- This authorization-record task did not create or inspect the inbox and did
  not execute intake. It created no packet directory, raw/normalized/candidate
  artifact, manifest, CSV, allowlist, sample, or NAV file and made no API,
  network, probe, fetch, backfill, `data/**`, or `results/**` action.
- At the time of its historical record, the only next step was to wait for the
  user to manually provide offline materials. That workflow is withdrawn and
  superseded by `AA-20260711-OFFICIAL-DISCOVERY-01`.
- The authorization becomes invalid at expiry, upon user withdrawal, any plan
  byte change, invalidation of the PASS or closeout, any operation outside
  `offline_intake_only`, or any unapproved pilot, route, input-root, or scope
  change.

## Assembly Plan Formal Approval Cutpoint

- 2026-07-11 independent formal closeout approves only the evidence-packet
  assembly method frozen in plan commit
  `6f6c24af4478809dbbf71c88c5461e0da8ffe688` after independent PASS review
  `b117b176e250b952aee0add4e97f2ba72ba8cc8c`.
- Formal closeout commit:
  `1aca06767cbe4426ae1ebf56f578dd0af10ccf65` (`docs: close real-source
  assembly plan status`). The closeout touched only the new formal-closeout
  record, `packet_index.md`, and the packet `README.md`.
- Formal transition:
  `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED` ->
  `ASSEMBLY_PLAN_APPROVED`; `assembly_plan_approved=true`.
- Approval scope is the assembly-method design only. `assembly_authorized=false`;
  evidence has not been received or assembled; the actual packet remains
  `REAL_SOURCE_PACKET_NOT_SUBMITTED`; and
  `read_only_evidence_probe_eligible=false`.
- `REAL_SOURCE_CONTRACT_APPROVED` remains unchanged. Source approval remains
  `not_approved`; no adjusted NAV source is approved; both backtest states stay
  blocked; `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, `production_allowed=false`, and `gate_unlock=false`.
- Only next step: separately request an explicit, bounded assembly
  authorization. Real evidence assembly must not begin before that separate
  authorization. A future assembly authorization would permit only offline
  assembly under the approved plan and would not establish packet admission,
  probe eligibility, execution authorization, source approval, adjusted NAV
  approval, real-backtest authorization, or Gate clearance.
- This closeout performed no real evidence collection, receipt, or assembly; no
  API, network/endpoint probe, fetch, backfill, third-party import validation,
  test, checker, pipeline, transform, or backtest; and no `data/**` or
  `results/**` write. It did not change `execution_score` or `buy_amount`.
- The plan body was not modified. Its working-tree and fixed-commit blob at
  closeout were both `e6844901dcd9100459a2daf2861e76ca2d7c2840`.
- Any later byte change to the plan immediately invalidates this approval,
  returns the plan to `ASSEMBLY_PLAN_REVIEW_READY`, and requires a new fixed
  plan commit, independent design review, and independent formal closeout.

## Minimum Real-Source Evidence Packet Contract Cutpoint

- 2026-07-11 second independent Sol design re-review of fixed assembly-plan
  commit `6f6c24af4478809dbbf71c88c5461e0da8ffe688` is recorded in
  `b117b176e250b952aee0add4e97f2ba72ba8cc8c` (`docs: second review real-source
  assembly plan`). Touched only the second-review report and `packet_index.md`.
- Verdict: **PASS**. F-01 through F-07 are **CLOSED**. New required findings: 0.
  New advisory findings: 0.
- Landing state from this design re-review only:
  `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`.
  `assembly_plan_approved` remains **false**. This review does **not** set
  `ASSEMBLY_PLAN_APPROVED`, `assembly_authorized`,
  `read_only_evidence_probe_eligible=true`, or any Gate/allowed flag.
- Prior first independent review
  `462966e1103f4be7af65bcf05d1ae67aa8a932f4` of `1cc0617...` remains the
  historical `PASS_WITH_REQUIRED_CHANGES` record; current plan status is driven
  by the second re-review of `6f6c24a`.
- Only next step: a **separate** independent formal closeout may set
  `ASSEMBLY_PLAN_APPROVED` for exact plan commit
  `6f6c24af4478809dbbf71c88c5461e0da8ffe688` if plan bytes are unchanged and this
  design-review PASS remains valid. Do not assemble real evidence, submit a
  packet, or discuss/execute a probe until formal closeout and a later separate
  assembly authorization exist.
- Formal status after this re-review:
  `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`;
  `assembly_plan_approved=false`;
  `REAL_SOURCE_CONTRACT_APPROVED` (contract baseline still
  `e2e11a126210d84d47ffd8efd72955e9b68a9167`);
  `REAL_SOURCE_PACKET_NOT_SUBMITTED`;
  `read_only_evidence_probe_eligible=false`;
  `BACKTEST_ELIGIBILITY_BLOCKED`; `BACKTEST_CREDIBILITY_BLOCKED`;
  `factor_mining_allowed=false`; `optimization_allowed=false`;
  `shadow_allowed=false`; `production_allowed=false`; `gate_unlock=false`.
- This re-review window ran no API, network/endpoint probe, fetch, backfill,
  sample generation, pytest, checker, pipeline, transform, backtest, or
  `data/**` / `results/**` write. Assembly-plan body and first independent review
  report were not modified.
- 2026-07-11 assembly-plan F-01..F-07 revision candidate frozen in
  `6f6c24af4478809dbbf71c88c5461e0da8ffe688` (`docs: revise real-source assembly
  plan`). Touched only
  `minimum_real_source_evidence_packet_assembly_plan.md` and `packet_index.md`.
- Prior independent Sol design review
  `462966e1103f4be7af65bcf05d1ae67aa8a932f4` of fixed plan commit
  `1cc0617e8c1d0cbe83fe151378b4ca98171427c4` was
  `PASS_WITH_REQUIRED_CHANGES`; that historical baseline is superseded for
  current plan design status by the second re-review PASS above.
- 2026-07-11 synthetic contract-mechanics documentation closeout is complete.
  The final synthetic review and index closeout commits are `44a1a4b` and
  `7746214`.
- `packet_index.md` and
  `total_return_transform_toy_final_code_review.md` now record final synthetic
  review `PASS`: `49 passed`, `45 subtests passed`, 4,000 positive property
  cases, 1,250 negative property cases, and common QDII chronology
  `economic <= publication <= visible <= observation` including no-valuation
  holiday states.
- This closes only synthetic contract mechanics. It does not approve a real
  source, transform, adjusted NAV, backtest, strategy input, or Gate action.
- Added
  `docs/evidence_packets/akshare_adjusted_nav_candidate/minimum_real_source_evidence_packet_contract.md`
  as the pre-probe admission contract for the official unit NAV plus official
  corporate-action candidate route.
- The contract requires, before any later probe is considered: legal publisher
  and upstream authority; exact endpoint/file/archive identity; permission for
  the actual access and evidence-retention method; source/schema/document and
  wrapper versions; official unit NAV semantics; complete distribution and
  split/conversion semantics; immutable corrections and as-of history; QDII
  economic/publication/first-visible/observation timing; single-count FX;
  authoritative inception-to-cutoff enumerability or no-event semantics; and a
  deterministic bounded no-write probe design.
- Core rule: a probe may verify documented behavior but may not discover or
  invent permission, publisher identity, economic field/event semantics,
  historical first visibility, revision history, or completeness rules.
- Minimum pilots remain `012922` and `021842` for future review scope only.
  This contract provides no real sample and approves neither fund nor source.
- The fixed contract baseline `e2e11a126210d84d47ffd8efd72955e9b68a9167`
  passed its fourth independent review in `d3c6966812cf269fae4c985082ca17b6f6d14d20`.
  N-01 and F-01 through F-07 are `CLOSED`; new required findings are zero.
- Formal contract status is now `REAL_SOURCE_CONTRACT_APPROVED` via formal
  closeout commit `ff24762ee35f81c4702eba4d2a27ca5021066c5b`. The reviewed
  normative baseline remains `e2e11a126210d84d47ffd8efd72955e9b68a9167`. The
  fourth-round `PASS` and this closeout approve contract design only; they are
  not source, packet, probe, transform, adjusted NAV, backtest, strategy-input,
  or Gate approval.
- Actual packet status remains `REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
  `read_only_evidence_probe_eligible=false`.
- Ordered status:
  1. Complete: synthetic contract mechanics.
  2. Complete: minimum real-source contract design and four independent
     reviews.
  3. Complete: formal contract status closeout
     (`REAL_SOURCE_CONTRACT_APPROVED`).
  4. Complete for design re-review only: assembly-plan revision
     `6f6c24af4478809dbbf71c88c5461e0da8ffe688` second independent Sol review
     `PASS` -> `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`; formal plan
     closeout still required separately; do not execute a probe.
  5. Then: after formal plan approval and separate assembly authorization,
     submit the real evidence packet.
  6. Then: independent packet admission review.
  7. Only after packet `PASS` may bounded probe eligibility be discussed.
  8. Probe execution still requires a separate, bounded, explicit authorization.
  9. After adjusted NAV and backtest Gate clearance, GP/RF factor research may
     be considered.
  10. RF remains only a research challenger after IC/IR prefilter and does not
      enter `buy_amount`.
- Currently forbidden: no GP, GA, or random-forest runs; no factor mining or
  optimization; no API or endpoint probe; no fetch, backfill, or real sample
  generation; no transform, checker, pipeline, or backtest; no `data/**` or
  `results/**` writes; no change to `execution_score` or `buy_amount`.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` and
  `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.

## Daily Signal Pipeline

- Stable daily entry is `python scripts\daily_pipeline.py signals --signals-only --signal-fund <fund> --fast-daily`.
- This entry is for "latest available NAV signal refresh", not "today's real-time market quote".
- For 012922 and 021842, the latest known NAV date during validation was 2026-07-02.
- Do not run full `daily_pipeline`, `daily_fetch`, `market_fetch.py`, LLM/news flows, or A-share full backfill unless the user explicitly asks.
- Do not use `git add -A`; keep future commits narrow and review staged files explicitly.

Confirmed commits:

- `f58caff Add signals-only signal pipeline mode`
- `33de7ad Clarify daily fetch signal boundaries`
- `5cdbada Guard stale optional market data merges`
- `c0bc241 Add fund signal argument baseline`

## Daily Signal Math Contract

- `docs\daily_signal_math_contract.md` is the authoritative contract for daily signal math definitions.
- Daily DCA uses high score = buy more; T-trading uses low score = buy/add and high score = sell/reduce.
- Do not directly reuse daily `execution_score` as a T-trading input.
- `resonance_score` is a legacy factor input and may affect `buy_amount` through `score -> execution_score -> buy_amount`.
- TFR, A-share market state, and GP/GA currently do not affect `buy_amount`.

## Research-Only DCA To T Bridge

- `scripts\research_dca_t_bridge.py` is research-only.
- It transforms `dca_execution_score` into `research_t_score = 100 - dca_execution_score`.
- `research_t_score` may be passed to `run_t_trading(..., t_scores=...)`.
- It must not affect `daily_strategy`, `buy_amount`, production trading, or shadow mode.
- Smoke run for 012922 produced no trades; this validates plumbing only, not strategy efficacy.
- Trigger coverage diagnostics are research-only and may be written under `results\research\dca_t_bridge_diagnostics`.
- Diagnostics may report score distribution, buy/sell trigger coverage, NAV/score date coverage, and a direct no-trade cause label. They must not be treated as return evidence or production approval.
- Threshold grid runs are research-only offline diagnostics. They may compare T buy/sell thresholds for trigger coverage, trade count, exposure, turnover, drawdown, and return noise, but must not record recommended thresholds or production advice.
- Scale sanity runs are research-only offline diagnostics. They may vary initial cash, T base buy amount, explicit buy/sell cost bps, and already selected threshold pairs to check whether tiny returns are amount-scale noise, cost sensitivity, or min-buy / position-cap effects. They must not record recommended thresholds, production settings, or shadow-mode candidates.
- T backtest signal/execution date separation is required: `t_scores` are aligned by `signal_date`, signals may only use information visible before `signal_date`, and actionable T signals execute on the next available NAV date for that fund.
- DCA-to-T bridge/grid/scale-sanity return outputs produced before the T signal/execution separation fix are pre-fix and not execution-realistic. They need to be rerun before any return, drawdown, turnover, or scale conclusion is cited.
- This fix scope is limited to research/backtest timing integrity. It does not change `daily_strategy` production `buy_amount`, production daily signals, shadow mode, factor mining, or parameter optimization.

### Post-Fix DCA To T Rerun

- After `ac84257`, T backtests execute signals on the next available NAV date.
- Post-fix diagnostics for 012922 over 2026-01-01 to 2026-06-30 still show no default entry trigger: buy 0/113, sell 7/113, n_trades=0.
- Post-fix threshold grid produced trades in 16/16 combinations, n_trades 57-108, total_return 0.00408% to 0.09076%, max_drawdown -0.03592% to -0.00166%.
- Post-fix scale sanity produced trades in 81/81 combinations, total_return 0.000395% to 12.1299%, max_drawdown down to -2.9433%.
- The evidence remains research-only. Returns are mainly threshold/exposure/scale effects, not production-ready alpha.
- Do not enter factor mining, parameter optimization, shadow mode, or production based on this result.

## Backtest Integrity Follow-Up Priorities

- After the T-trading cost/constraint foundation, the next priority remains backtest framework integrity. Do not start factor mining, parameter optimization, shadow mode, or production wiring until the remaining High findings are addressed or explicitly accepted as research-only limitations.
- Remaining high-priority repair areas are adjusted/accumulated NAV data coverage, real fund constraint coverage, real business-day/QDII fund-rule settlement calendars, locked baselines, and portfolio-level validation.
- Current portfolio/accounting math is credible only inside the declared research/backtest contracts: signal/execution separation, fixture settlement lag, confirmed positions, pending subscriptions, pending redemption receivable, and fee attribution are covered by tests and baseline fixtures.
- Current return conclusions are not production-trustworthy yet. The blockers are no approved production `adjusted_nav` source, only three tracked `acc_nav` pilot files, mostly legacy/unit-only local NAV files, six frozen-universe QDII codes missing local NAV, and unresolved QDII FX/dividend/split/NAV-lag/calendar/fund-rule contracts.
- The read-only backtest credibility gate is now complete and intentionally reports the current local state as blocked. The next implementation priority is a blocker remediation route audit: decide how to close or explicitly accept each credibility blocker before factor mining, optimization, shadow observation, or production wiring.
- Existing T research outputs after `ac84257` are execution-timing realistic, but they are still not full real-world executable results. Lot-level short-redemption fees, redeem suspension, purchase suspension, minimum redeem constraints, `fee_schedule`, and calendar-day confirmation/settlement lag only apply when explicitly supplied to the research backtest; QDII quota limits, real business-day/QDII settlement calendars, complete real fee-table coverage, and NAV return integrity remain open.
- DCA historical backtests can apply historical purchase status, minimum purchase, daily limit, and cash budget when `purchase_constraints` is explicitly supplied. Default `purchase_constraints=None` preserves old model-amount behavior.
- NAV return integrity remains an open audit item. The data layer should record NAV type metadata, distinguish unit NAV from accumulated or adjusted NAV where available, and avoid treating dividend-driven unit NAV drops as strategy loss without an explicit choice.
- Any future DCA-to-T diagnostics, grid, or scale-sanity output must state the active execution assumptions: next-NAV execution, cost bps, redeem cost bps, whether short-redemption penalties are modeled, and whether purchase/redeem constraints are active.

### Backtest Credibility Gate Status

- `scripts\check_backtest_credibility.py` now implements the read-only backtest credibility gate before any factor mining, parameter optimization, shadow mode, or production discussion resumes.
- The gate reuses the existing NAV basis coverage inventory and accumulated-NAV allowlist guard rather than introducing new data classification rules.
- Inputs default to the current manifest, NAV directory, funds universe, fund names, and `docs\qdii_nav_backfill_allowlist.csv`; output is table/JSON to stdout only.
- Output includes total codes, universe codes, missing NAV count, adjusted NAV complete count, acc NAV complete count, unit-only degraded count, production_allowed count, research_only count, QDII missing NAV codes, approved pilot codes, candidate codes, blockers, and final status.
- Current local status is `BACKTEST_CREDIBILITY_BLOCKED`, not pass. Observed blockers are `missing_adjusted_nav_source`, `unit_only_degraded_nav`, and `qdii_universe_missing_nav`.
- `b7bd04f Add backtest credibility blocker taxonomy` is complete and synced to `origin/master`. It adds blocker taxonomy / policy-boundary tests only; it is not a NAV backfill, production approval, shadow approval, factor-mining approval, or optimization approval.
- The legacy gate blockers remain `missing_adjusted_nav_source`, `unit_only_degraded_nav`, and `qdii_universe_missing_nav`. The detailed remediation taxonomy is `no_approved_adjusted_nav_source`, `acc_nav_research_basis_only`, `unit_only_in_universe_remediation_queue`, `unit_only_out_of_universe_legacy_observed`, and `frozen_universe_missing_nav_policy`.
- Current coverage snapshot: `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3`, `unit_only_in_universe=127`, `unit_only_out_universe=1850`, and missing universe NAV codes are `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`.
- QDII market-contract blockers remain docs/policy notes only and do not enter gate logic yet: FX basis, dividends, splits, cross-market NAV publication lag, China+overseas calendars, fund-company settlement rules, and sales-channel rules.
- The gate keeps the same boundary: no factor mining, no optimization, no shadow mode, no production approval, no `data/**` or `results/**` writes, and no network/fetch calls.
- Tests use tmp fixtures and cover unit-only NAV, missing adjusted NAV, acc-only not being production-grade, missing universe NAV, production_allowed=true failure, JSON/table stdout, no `data/**` or `results/**` writes, and no network/fetch calls.

### Unit-Only Degraded NAV Stratification Audit

- This read-only audit is documented against current HEAD `550898d` (`Document frozen-universe missing NAV triage`).
- The credibility gate remains `BACKTEST_CREDIBILITY_BLOCKED`; this audit does not change gate allowed flags or approve factor mining, optimization, shadow mode, or production.
- Current `unit_only_degraded_nav` total is 1977: 127 in-universe remediation queue rows and 1850 out-of-universe legacy observed rows.
- All 1977 rows are legacy `nav` column rows with `legacy_nav_column_unit_nav_unadjusted`; no partial `acc_nav` or `adjusted_nav` secondary reason is mixed into this bucket.
- The 127 in-universe unit-only rows are the blocker main remediation queue.
- The 1850 out-of-universe legacy observed rows do not close the blocker and must not be used as blocker remediation evidence.
- Out-of-universe stratification: 35 explicit QDII future `acc_nav` candidates, 10 overseas/global/Hang Seng keyword future candidates, 4 Hong Kong Stock Connect observe-or-exclude candidates requiring manual universe confirmation, and 1801 obvious non-QDII legacy observed / exclude rows.
- The 35 explicit QDII plus 10 overseas keyword rows are only a future `acc_nav` candidate queue. They are not dry-run approved and must not be added to `docs\qdii_nav_backfill_allowlist.csv` without a future explicit policy change.
- The 4 Hong Kong Stock Connect rows need manual confirmation of universe identity before any remediation decision.
- The 1801 obvious non-QDII out-of-universe rows should remain legacy observed / exclude queue and must not enter factor mining, optimization, shadow mode, or production.
- Unit-only NAV remains degraded research-only evidence, not a production-grade return basis. `acc_nav` remains distinct from `adjusted_nav`.
- Recommended remediation order: first fix the 127 in-universe unit-only rows; then review the 35 explicit QDII plus 10 overseas keyword future candidates; then separately confirm the 4 Hong Kong Stock Connect rows; keep the 1801 obvious non-QDII rows as legacy observed / exclude queue.

### Adjusted NAV Source Feasibility Audit

- This is a docs-only, read-only feasibility audit after pushed commit `e7ba981 Document unit-only NAV remediation stratification`. It does not add code taxonomy, tests, policy rows, data/results, backfill, network fetches, or AkShare calls.
- Current conclusion: there is no trusted or approved `adjusted_nav` source. `data/historical/nav` has 1980 CSV files, and 0 files contain an `adjusted_nav` field.
- The credibility gate remains `BACKTEST_CREDIBILITY_BLOCKED`: `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3`, and `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, `production_allowed=false`.
- Coverage output has `adjusted_nav_complete_codes=[]`.
- The three complete positive `acc_nav` rows are research-only, not adjusted NAV:
  - `012922` 易方达全球成长精选混合(QDII)人民币C: in universe, `acc_nav_research_only`.
  - `017641` 摩根标普500指数(QDII)人民币A: out-of-universe candidate, `acc_nav_research_only`.
  - `021842` 国富全球科技互联混合(QDII)人民币C: in universe, `acc_nav_research_only`.
- Manifest state for all three pilot rows is `has_acc_nav=true`, `has_adjusted_nav=false`, `return_basis=acc_nav_research_only`, `production_allowed=false`, and `degraded_reason=missing_adjusted_nav`.
- Allowlist `expected_nav_basis` distribution is `acc_nav=3`, `missing_nav_file=6`, and `adjusted_nav=0`.
- `acc_nav` is not `adjusted_nav`; it can only be a research basis and must not be used for production-grade return claims.
- `missing_adjusted_nav_source` cannot be eliminated by documentation alone. The current detailed blockers `no_approved_adjusted_nav_source` and `acc_nav_research_basis_only` are the valid current split.
- `adjusted_nav_source_candidate_unverified` and `adjusted_nav_source_contract_missing` are future taxonomy only. They should not be emitted now because there is no local candidate-source evidence.
- To remove this blocker, a future implementation must provide the provider/source name, field definition, adjustment convention, dividend/split/FX treatment, publication lag, schema, sample files, complete positive validation, source contract documentation, and tests.
- Remediation order: first define the adjusted NAV source contract; then obtain sample files and schema; then run read-only coverage proof; then consider gate taxonomy expansion to source-candidate-unverified / contract-missing; only after that consider backfill or production gate unlock. Current work does none of those implementation steps.
- Factor mining, optimization, shadow mode, and production remain prohibited.

### Adjusted NAV Source Contract Docs MVP

- Added `docs\adjusted_nav_source_contract.md` as a short contract decision note for what can count as a qualified adjusted NAV source.
- This is docs-only. It is not parser logic, not a schema, not fixture or test work, and not gate logic.
- The note keeps `acc_nav` separate from `adjusted_nav` and keeps the allowlist separate from source-contract truth.
- The credibility gate remains `BACKTEST_CREDIBILITY_BLOCKED`; `missing_adjusted_nav_source` remains active, `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, and all allowed flags remain false.
- The future taxonomy names in the note are vocabulary only and must not be emitted by the current real gate.
- `662bb6f Document adjusted NAV source contract` is complete and synced to `origin/master`.
- Today's NAV credibility work makes the blockers and governance route clearer; it does not make current backtest return results production-trustworthy.
- The credible part is the read-only gate / policy boundary: it keeps factor mining, optimization, shadow mode, and production disabled while NAV basis blockers remain open.

### Adjusted NAV Source Proof Contract Next Step

- This docs-only closure expands `docs\adjusted_nav_source_contract.md` from a short decision note into the read-only source-proof contract for any future adjusted NAV candidate.
- The contract now requires a source identity bundle: provider, endpoint/file, license or terms, retrieval method, source version/publication date, sample scope, and field schema.
- Field semantics must prove what `adjusted_nav` means before any candidate can enter the evidence chain: dividend/distribution reinvestment, split/share-class treatment, FX/currency basis, fees or costs, adjustment convention, and base/indexing rules must be explicit.
- `unit_nav`, legacy `nav`, and `acc_nav` remain separate identities. They cannot be renamed, inferred, or policy-approved into `adjusted_nav`; docs, allowlist rows, manifest flags, screenshots, partial samples, or unknown-schema CSVs cannot create adjusted NAV truth.
- QDII timing semantics must be explicit before any future use: `valuation_date`, publication timestamp/date, `visible_date`, `trade_date`, execution availability, NAV publication lag, China/overseas holiday behavior, and stale NAV handling.
- Coverage and data-quality entry requirements are frozen-universe coverage, complete positive values, duplicate-date rejection or deterministic correction, monotonic dates, explicit missing-data policy, and row-level basis markers with `production_allowed=false`.
- Reproducibility requirements are a candidate-source contract file, sample checksum, manifest/checksum record, config, read-only command, commit, and checker/test version.
- Rejection rules are explicit: documentation alone, allowlist policy, `acc_nav`, accumulated/cumulative NAV, unit NAV, partial samples, unknown field semantics, unknown FX/dividend/split/publication-lag treatment, or any path requiring fetch/backfill/`data/**`/`results/**` writes cannot clear `missing_adjusted_nav_source`.
- The current gate remains `BACKTEST_CREDIBILITY_BLOCKED`; current eligibility remains `BACKTEST_ELIGIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- No checker/test change is required in this round because there is no candidate-source input surface yet and existing eligibility fixtures already reject `acc_nav` impersonation, unit-only production claims, unknown NAV basis, write/fetch/backtest flags, and forbidden permission flags. The next minimal checker/test gap is future-only: a read-only candidate-source evaluation fixture that consumes tiny local fixtures and verifies this contract before any real source, manifest, or gate re-evaluation is considered.

### In-Universe Unit-Only NAV Remediation Queue Audit

- This docs-only audit record is complete and synced in `b23de72 Document unit-only NAV queue and opacity rejection`. It does not change code, tests, data/results, allowlist policy, backfill behavior, factor mining, optimization, shadow mode, production, `daily_strategy`, DCA sizing, `core/trading/**`, or `api/**`.
- The 127 in-universe unit-only degraded NAV rows have been audited as read-only evidence and cannot be released from the credibility gate.
- Current gate status remains `BACKTEST_CREDIBILITY_BLOCKED`: `adjusted_nav_complete_count=0`, `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- All 127 rows have `source=nav_file+universe`, CSV fields `date|nav|daily_return_pct`, `nav_basis_used=nav`, and `degraded_reason=legacy_nav_column_unit_nav_unadjusted`.
- All 127 rows are absent from the current `docs\qdii_nav_backfill_allowlist.csv`. This is not a conflict; it means these rows have not entered an explicit policy decision.
- This audit does not modify `docs\qdii_nav_backfill_allowlist.csv`, add policy rows, approve dry-run backfill, or create a new policy CSV.
- Queue split status for the 127 in-universe unit-only rows:
  - 16 manual identity confirmation rows are reproducible hard facts: `000043`, `002393`, `003385`, `003387`, `004998`, `012228`, `022888`, `024773`, `025662`, `050015`, `070012`, `160141`, `164906`, `241001`, `501029`, and `501300`. All 16 are inside the 127 in-universe unit-only rows.
  - The remaining pool after removing those 16 rows is a reproducible hard fact: 127 - 16 = 111 rows.
  - The former 60 explicit-QDII / 51 possible-exclusion split is `pending_reproducible_rule`, not a locally reproducible classification result. The complete 51 code set is not present in local docs, scripts, tests, policy, or machine-readable data.
  - `docs/project_memory.md` currently provides only representative 51 examples: `005963` 宝盈人工智能股票C, `007942` 恒生前海恒扬纯债债券C, and `020357` 华夏半导体材料设备ETF联接C. These examples must not be expanded into a fabricated 51-row table.
  - `scripts\check_backtest_credibility.py` does not calculate the 60/51 split; it reads policy codes from the allowlist and reports gate/blocker status. A QDII keyword reverse rule produced 78/33, not 60/51, and would misclassify known exclusion sample `007942` to the retain side, so it is not an accepted reproducible split rule.
  - 127 blocked pending adjusted-source-contract rows. This is a covering layer, not a mutually exclusive queue; every row remains blocked by `missing_adjusted_nav_source` and the missing adjusted NAV source contract.
  - 0 missing name/type/policy conflict rows.
- Even if a future review obtains complete `acc_nav` for any confirmed row, that can only become research-basis evidence after explicit policy approval; it still cannot clear `missing_adjusted_nav_source` or create production-grade adjusted NAV evidence.
- Policy work must wait until a reproducible classification rule is defined and explicit decisions exist. The 67 asserted uncertain rows remain prohibited from `docs\qdii_nav_backfill_allowlist.csv`; confirmed or uncertain rows must not receive dry-run or production approval from this docs-only record.
- Until the adjusted NAV source contract exists and policy decisions are explicit, these 127 rows remain unit-only degraded blockers and must not feed factor mining, parameter optimization, shadow observation, production wiring, or production return claims.

### Backtest Opacity Rejection Principle

- The current credibility governance is traceable, but current backtest return results are still not production-trustworthy. The credible state is the blocked gate plus the explicit false permission boundary.
- The backtest framework must reject opaque results by default. A result without explicit data basis, return basis, timing basis, policy/universe basis, and production boundary can only be `BACKTEST_CREDIBILITY_BLOCKED` or explicitly research-only; it must not be interpreted as a credible backtest.
- An opaque pass is more dangerous than a blocked result. The framework must prefer `BACKTEST_CREDIBILITY_BLOCKED` over an opaque pass whenever evidence is incomplete.
- Data basis opacity is a rejection condition: unknown NAV source, unknown field meaning, or unknown `unit_nav` / `acc_nav` / `adjusted_nav` identity must block credibility.
- Return basis opacity is a rejection condition: `acc_nav` must not impersonate `adjusted_nav`, unit-only NAV must not impersonate total return, and docs or policy notes must not impersonate a real data source.
- Timing basis opacity is a rejection condition: signal date, visible-data date, execution date, NAV publication date, confirmation date, and settlement date must be distinguished before a result can be trusted.
- Policy/universe opacity is a rejection condition: every fund must have a recorded reason for being in the universe, being eligible for backfill, or being excluded. The allowlist must not carry unconfirmed fund identity.
- Production-boundary opacity is a rejection condition: `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false` are the default state. Each flag may only be opened by a complete evidence chain for that specific permission.
- Blockers cannot be removed by docs-only work, assumption, naming, or intent. They require concrete evidence and, where applicable, code/tests/policy/data changes in an approved future scope.
- Current effective gate status must remain `BACKTEST_CREDIBILITY_BLOCKED`, and current allowed flags must remain all false.

### Unit-Only Universe Split Rule Decision Package

- This docs-only decision package supersedes the immediate TODO recorded after `a5be08d` and the next-step reminder in `271dd7f`. It changes only governance memory; it is not code, tests, allowlist policy, data/results, backfill, network fetch, factor mining, optimization, shadow mode, or production work.
- Accepted local candidate rule input: current read-only NAV basis coverage rows for the 127 in-universe unit-only degraded NAV rows, the recorded 16 manual identity confirmation codes, and the universe `fund_name` field for the remaining rows.
- Deterministic rule steps:
  - Start with the 127 rows where the local NAV coverage row is in-universe, unit-only, and degraded by `legacy_nav_column_unit_nav_unadjusted`.
  - Remove the 16 recorded manual identity confirmation codes: `000043`, `002393`, `003385`, `003387`, `004998`, `012228`, `022888`, `024773`, `025662`, `050015`, `070012`, `160141`, `164906`, `241001`, `501029`, and `501300`.
  - On the remaining 111 rows, split by whether the universe `fund_name` exactly contains the literal ASCII substring `QDII`; do not use regex expansion, synonym expansion, translated keywords, universe `type`, allowlist status, manifest status, or NAV filename evidence for this split.
- Count-level result: 16 manual identity rows plus 111 rule-evaluable rows; the 111 rows split into 60 exact-`QDII` rows and 51 no-exact-`QDII` rows.
- Known sample protection: `007942` 恒生前海恒扬纯债债券C, `005963` 宝盈人工智能股票C, and `020357` 华夏半导体材料设备ETF联接C all fall on the no-exact-`QDII` side and are not misclassified into the exact-`QDII` bucket.
- This is a locally machine-reproducible candidate split rule at count level. It is not a row-level historical reconstruction of the old 60/51 lists, because the complete old 60-code and 51-code lists are not present in local docs, scripts, tests, policy CSVs, or other machine-readable evidence.
- Rejected split routes remain rejected:
  - The broad keyword reverse rule is not acceptable: it produced 78/33 rather than 60/51 and misclassified known exclusion sample `007942` to the retain side.
  - Universe `type` alone is not acceptable: it mixes `active`, `bond`, `passive`, `other`, and policy buckets and does not encode QDII identity or NAV basis.
  - `docs\nav_historical_manifest.csv` is not acceptable for this split: it covers only the three pilot NAV rows and does not cover the 127-row unit-only queue.
  - `docs\qdii_nav_backfill_allowlist.csv` is not acceptable for this split: current overlap with the 127 in-universe unit-only rows is 0, and the allowlist remains a policy/backfill guard rather than an unverified queue.
  - NAV file presence, filename, or unit-only NAV columns are not acceptable as QDII identity evidence and cannot distinguish confirmed QDII from possible exclusions.
- Governance state is unchanged: all 127 rows remain unit-only degraded blockers with no approved adjusted NAV source; the gate remains `BACKTEST_CREDIBILITY_BLOCKED`, with `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- This package does not modify `docs\qdii_nav_backfill_allowlist.csv`, approve any dry-run or real backfill, approve any `acc_nav` or `adjusted_nav` source, release any row from the credibility blocker, or authorize factor mining, parameter optimization, shadow observation, production wiring, production trading, or production return claims.
- Next recommended step: after this docs-only decision package, assign a separate minimal read-only audit script design only if the rule needs to become a repeatable checker output. If no repeatable output is needed, keep this as documentation-only governance and do not add machinery.

### Unit-Only Universe Split Rule Audit Script MVP

- `scripts\audit_unit_only_universe_split_rule.py` is complete as a minimal read-only governance audit with focused tests in `tests\test_audit_unit_only_universe_split_rule.py`. It is not a gate unlock, backfill, allowlist approval, factor-mining approval, optimization approval, shadow approval, or production approval.
- The audit CLI prints to stdout only: default table output or `--json`. Fixture override parameters are input paths only; the script has no output/write parameter and must not write `data/**`, `results/**`, policy CSVs, manifests, or research artifacts.
- The split rule remains the literal universe-name rule: after removing the 16 manual identity rows from the 127 in-universe unit-only degraded rows, classify the remaining 111 rows by exact ASCII `QDII` containment in `data\historical\funds_universe.csv` `name` / `fund_name`. `data\fund_names.json` must not replace the universe `fund_name` rule.
- Current real audit output is locked at `unit_only_in_universe=127`, `manual_identity=16`, `remaining=111`, `exact_qdii=60`, and `no_exact_qdii=51`.
- Known exclusions `005963`, `007942`, and `020357` are on the no-exact-`QDII` side. Current `allowlist_overlap=0`, `adjusted_nav_complete_count=0`, and gate status remains `BACKTEST_CREDIBILITY_BLOCKED`.
- Current allowed flags remain all false: `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- The audit does not approve any allowlist rows, NAV backfill, factor mining, parameter optimization, shadow observation, production wiring, production trading, or production return claims. It also does not treat unit-only NAV or `acc_nav` as adjusted NAV.

### Backtest Evidence Layer Matrix

- This docs-only governance layer is recorded after `f9644e8 Add unit-only universe split audit`. It is not the start of strategy backtesting; it defines the evidence qualifications and gate boundaries required before any backtest can become credible.
- Current gate remains `BACKTEST_CREDIBILITY_BLOCKED`. Current snapshot: `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3` research-only, `unit_only_in_universe=127`, `unit_only_out_universe=1850`, and missing universe NAV codes are `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`.
- The unit-only split audit is locked at `127 / 16 / 111 / 60 / 51`. The current allowed flags remain `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- Under this gate, only docs, read-only audit/checker design, and fixture-level credibility work may proceed. Unit-only NAV and `acc_nav` cannot produce production-grade return evidence.

| Evidence Class / 数据证据类型 | 当前状态 | 是否允许 under `BACKTEST_CREDIBILITY_BLOCKED` | 可用于什么 | 禁止用于什么 | required evidence | blocking failure | promotion condition |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `adjusted_nav` | No approved source; complete count is `0`. | Only docs/read-only source-contract evaluation is allowed. | Future qualified total-return basis candidate. | Cannot be assumed, synthesized from `unit_nav` / `acc_nav`, or used for current production returns. | Approved source contract, schema, sample files, dividend/split/reinvestment/FX/calendar/lag definitions, complete positive coverage, manifest and tests. | `missing_adjusted_nav_source`, ambiguous field definition, incomplete coverage, or no provider contract. | Complete approved adjusted NAV coverage plus reproducible validation and explicit gate promotion. |
| `acc_nav` | Three complete positive pilot rows: `012922`, `017641`, `021842`; all research-only. | Yes, for research-only inventory, pilots, fixtures, and checker evidence. | Limited research return basis and schema regression samples. | Must not impersonate `adjusted_nav` or support production-grade return claims. | Manifest/allowlist identity, complete positive `acc_nav`, `has_adjusted_nav=false`, `return_basis=acc_nav_research_only`, `production_allowed=false`. | Treating `acc_nav` as adjusted NAV, missing policy row, partial/negative coverage, or production flag. | Can expand only as explicit research-basis evidence after policy approval; cannot promote to adjusted NAV without a real adjusted source. |
| `unit_nav` / `nav` | Legacy/unit-only degraded NAV dominates; `127` in-universe and `1850` out-of-universe. | Yes, only as degraded observation, execution price input, or fixture basis with markers. | Trade-share math, degraded research fixtures, and blocker inventory. | Production total-return evidence, dividend-aware return claims, factor mining, optimization, shadow, or production. | Explicit `unit_nav_unadjusted` marker, source path, date coverage, universe status, and degraded reason. | Missing marker, mislabeled `acc_nav` / `adjusted_nav`, or unqualified return use. | Replace with approved `adjusted_nav` or explicit research `acc_nav`; unit-only alone never promotes. |
| `missing_nav_file` | Frozen universe blockers: `026207`, `026247`, `026292`, `026439`, `026647`, `026704`. | Yes, as blocker evidence only. | Gap inventory, gate failure, and remediation queue. | Return construction, silent exclusion, or pass-through universe coverage. | Frozen-universe membership plus explicit missing-file policy row / checker output. | Missing universe code omitted from guard output or treated as eligible. | A qualified NAV file with basis metadata and policy validation is added in a future approved scope. |
| allowlist-approved source | Allowlist supports dry-run policy boundaries; `adjusted_nav=0`, `acc_nav=3`, `missing_nav_file=6`; production approval is false. | Yes, as policy guard evidence. | Dry-run eligibility boundaries and explicit deny/allow records. | Source truth, universe truth, production approval, or adjusted NAV proof. | Explicit row with expected basis, approval flags, reason, universe status, and no production flag. | Row absence, stale policy, `approved_for_production=true`, or using policy as source evidence. | Future policy update after source contract, validation, and explicit approval. |
| manual identity confirmation | `16` in-universe unit-only rows are confirmed identity facts. | Yes, identity evidence only. | Unit-only queue split and manual confirmation trail. | NAV-basis promotion, backfill approval, production returns, or fabricated row expansion. | Recorded code list, confirmation source/notes, and reproducible linkage to the 127-row queue. | Incomplete/fabricated list or using identity as return evidence. | Machine-readable review record may improve governance; still needs NAV source evidence for return promotion. |
| universe membership | Frozen universe is the membership boundary for current gate checks. | Yes, for read-only membership and gap checks. | Eligibility boundary, missing-NAV blocker detection, and audit scope. | QDII identity proof by itself, NAV source proof, or production eligibility. | Versioned universe file, fund code/name, membership reason, and checker reconciliation. | Silent universe drift, future-adjusted membership, or missing reason. | Explicit versioned universe policy and reproducible checker acceptance. |
| `fund_name` exact-QDII split | After removing the 16 manual rows, 111 rows split into 60 exact-`QDII` and 51 no-exact-`QDII`. | Yes, for count-level read-only triage. | Prioritizing unit-only remediation and preserving known exclusions. | Old row-list reconstruction, allowlist approval, NAV basis proof, or production evidence. | Universe `fund_name` literal ASCII `QDII` containment rule and locked counts. | Regex/synonym expansion, `data\fund_names.json`, allowlist overlap, or NAV filename evidence replacing the rule. | Repeatable checker output or decision record; still blocked until NAV basis evidence exists. |
| corporate action / dividend / reinvestment evidence | Not approved locally. | Docs/read-only contract design only. | Defining requirements for adjusted-return eligibility. | Adjusting returns, correcting unit-NAV drops, or production-grade attribution. | Provider method, dividend/distribution/reinvestment fields, split handling, tests, and source contract. | Missing distribution method, unverified adjustment convention, or dividend-driven unit-NAV loss treated as strategy loss. | Verified corporate-action source and tested adjusted-return construction. |
| FX / QDII calendar / publication lag evidence | Open policy blockers; currently docs/fixture notes only. | Docs/read-only fixture design only. | Timing assumptions, no-lookahead checks, and future QDII contract requirements. | Same-day QDII execution claims, production timing, or gate unlock. | FX basis, China+overseas calendar, NAV publication lag, confirmation/settlement rules, and sales-channel constraints. | Unknown lag/calendar/FX basis or using unavailable NAV in signals/execution. | Real contract + calendar fixtures + no-lookahead tests + explicit promotion. |
| research factor input | Factor mining remains disabled. | Only docs/read-only eligibility design and fixture metadata are allowed. | Future sandbox input qualification after data gates improve. | New factor mining, optimization, shadow candidates, production signals, or parameter recommendations. | Input source, visible-date timing, NAV basis marker, universe policy, and research-only flag. | Input derived from blocked NAV, future information, or unqualified outputs. | Eligibility checker and research sandbox gate pass after NAV/return blockers are handled. |
| backtest output artifact | Existing outputs are not production-trustworthy under current gate. | Read-only audit labels and fixture outputs only. | Fixture math validation, diagnostics, and blocker visibility. | Alpha claims, strategy approval, production return evidence, shadow/production promotion. | Data basis, return basis, timing basis, cost/constraint assumptions, universe version, commit, config, and reproducibility manifest. | Opaque output missing basis/timing/policy/reproducibility evidence. | Full module gate pass, reproducible artifact, and explicit promotion approval. |

| Module Gate Matrix / 模块门禁 | `allowed_under_BACKTEST_CREDIBILITY_BLOCKED` | allowed activity | forbidden activity | required artifact | promotion condition |
| --- | --- | --- | --- | --- | --- |
| Data Source Contract Layer | Yes, docs/read-only only. | Define source contracts, field meanings, and validation requirements. | Network fetch, backfill, provider scraping, or source substitution. | Adjusted/acc/unit NAV source contract and sample/schema checklist. | Approved source contract with samples and validation plan. |
| NAV Basis / Adjusted NAV Eligibility Layer | Yes, read-only inventory/checker/fixture only. | Classify NAV basis and record degraded reasons. | Treating `acc_nav` or unit-only `nav` as adjusted NAV. | NAV basis coverage report, manifest fields, and blocker taxonomy. | Complete qualified adjusted NAV coverage or explicit research-only downgrade path. |
| Frozen Universe / Membership Layer | Yes. | Read-only membership reconciliation and missing-NAV blocker tracking. | Silent universe edits, future-adjusted membership, or automatic keyword inclusion. | Frozen universe version, membership reasons, and missing codes list. | Versioned universe policy accepted by checker. |
| Corporate Action / Distribution / Reinvestment Evidence Layer | Docs/read-only only. | Define dividend, split, distribution, and reinvestment evidence requirements. | Synthetic adjustment, inferred reinvestment, or production return correction. | Corporate-action evidence contract and fixture cases. | Verified source + tests proving adjusted-return construction. |
| Return Construction Layer | Fixture/design only. | Specify return basis precedence, no-lookahead timing, and degraded labels. | Production-grade returns from unit-only or `acc_nav` evidence. | Return-basis manifest, timing contract, and validation fixtures. | NAV basis and corporate-action gates pass with reproducible return tests. |
| Signal / Factor Research Sandbox Layer | Docs/read-only eligibility only. | Define eligible inputs and timing constraints. | Factor mining, optimization, shadow candidates, or production signals. | Factor-input eligibility checklist with visible-data timing and NAV basis tags. | Explicit research sandbox promotion after data/return gates are no longer blocked. |
| Backtest Execution Layer | Fixture-level only. | Validate execution timing, next-NAV assumptions, and diagnostic labels. | New strategy backtests for performance claims or parameter selection. | Frozen config, execution assumptions, and fixture ledger. | Return construction, costs, constraints, and reproducibility gates pass. |
| Cost / Slippage / Trading Constraint Layer | Fixture/design only. | Record fee, slippage, lot, suspension, quota, and settlement assumptions. | Real executable claims without full constraints. | Fee/constraint/calendar contract and tests. | Real fee tables, calendar rules, and constraint coverage are validated. |
| Performance Attribution Layer | Docs/read-only only. | Define attribution fields and reject opaque metrics. | Attribution or alpha claims from blocked returns. | Equity curve basis, benchmark, cash-flow, exposure, and metric provenance. | Credible backtest artifact exists with complete return and execution evidence. |
| Audit Manifest / Reproducibility Layer | Yes, read-only/checker/fixture only. | Define required manifests, checksums, configs, and commit references. | Writing new result artifacts or treating ad hoc outputs as approved evidence. | Input checksum manifest, config, commit, command, and output-basis record. | Reproducible run can be independently checked against frozen inputs. |
| Gate / Promotion Layer | Yes, status documentation and checker boundary only. | Keep `BACKTEST_CREDIBILITY_BLOCKED` explicit and list blockers. | Flipping allowed flags, gate bypass, factor mining, optimization, shadow, or production. | Gate report with blockers and false permission flags. | Evidence chain closes all blockers and receives explicit future approval. |

- Governance conclusion: the current gate remains `BACKTEST_CREDIBILITY_BLOCKED`; current work can only advance docs, read-only checks, checker design, and fixture-level validation.
- Do not start factor mining, parameter optimization, shadow observation, or production wiring from this state.
- Unit-only NAV and `acc_nav` cannot create production-grade return evidence. The minimal backtest eligibility checker step is now recorded below.

### Backtest Eligibility Checker MVP

- `3da22ac Add backtest eligibility checker` is complete and pushed. It adds `scripts\check_backtest_eligibility.py` and `tests\test_check_backtest_eligibility.py`.
- `906af5b Document backtest eligibility checker` is the local docs-only memory closure for this MVP. It changes only `docs\project_memory.md`; it does not change checker logic, tests, data/results, allowlist policy, manifest, factor mining, optimization, shadow mode, or production wiring.
- The checker only answers whether the current inputs are eligible to enter the backtest layer. It does not run strategy backtests, generate returns, approve allowlist rows or NAV backfill, or unlock the credibility gate.
- Current real expected run result is exit `1` with status `BACKTEST_ELIGIBILITY_BLOCKED`; the overall gate remains `BACKTEST_CREDIBILITY_BLOCKED`.
- Current snapshot remains `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3`, `unit_only_in_universe=127`, `unit_only_out_universe=1850`, and missing universe NAV codes are `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`.
- `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- Unit-only NAV and `acc_nav` must not be treated as production-grade return evidence or as `adjusted_nav`.
- Allowed work is limited to docs, read-only audits/checkers, checker fixtures, and research plumbing without strategy conclusions.

### Backtest Credibility Blocker Remediation Route Audit

- This is a docs-only, read-only remediation route audit for the current `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED` state. It does not change checker logic, tests, strategy code, `data/**`, `results/**`, allowlist policy, manifest rows, factor mining, optimization, shadow mode, or production wiring.
- Existing checker output and project memory are sufficient for this audit route: `scripts\check_backtest_credibility.py` emits the legacy blockers `missing_adjusted_nav_source`, `unit_only_degraded_nav`, and `qdii_universe_missing_nav`; `scripts\check_backtest_eligibility.py` adds eligibility blockers and warnings around source contracts, unit-only rows, missing universe NAV, `acc_nav` impersonation, and forbidden permission flags. Calendar and portfolio-validation blockers remain documented governance blockers, not current gate-output blocker names.
- Current gate remains `BACKTEST_CREDIBILITY_BLOCKED` and current eligibility remains `BACKTEST_ELIGIBILITY_BLOCKED`. `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

| blocker | current evidence | why blocked | allowed next step | forbidden misuse | promotion condition |
| --- | --- | --- | --- | --- | --- |
| `missing_adjusted_nav_source` | Credibility checker reports `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, and blocker `missing_adjusted_nav_source`; memory records no approved adjusted NAV source contract. | There is no provider/source contract proving field meaning, dividend/split/reinvestment/FX treatment, NAV lag, schema, samples, and complete positive coverage. | Docs-only source-contract review, read-only schema/sample evaluation if a source candidate is explicitly supplied, and fixture tests for rejection semantics. | Do not synthesize adjusted returns from `unit_nav` or `acc_nav`; do not treat policy notes, allowlist rows, or docs as a data source; do not use current returns for factor mining, optimization, shadow, or production. | A future approved source contract plus reproducible schema, samples, full coverage proof, manifest/checker evidence, and explicit gate re-evaluation. |
| `unit_only_degraded_nav` | Credibility checker reports unit-only degraded rows; current memory snapshot is `unit_only_in_universe=127`, `unit_only_out_universe=1850`, total `1977`. | Legacy `nav` / `unit_nav` rows are unadjusted and can distort dividend-aware return, drawdown, IC, TFR, and DCA/T conclusions. | Keep the 127 in-universe rows as the main remediation queue; add only read-only classification/checker fixtures until an approved source or explicit research-basis policy exists. | Do not use out-of-universe legacy observed rows as remediation evidence; do not relabel `unit_nav` as total-return evidence; do not silently exclude in-universe rows to improve status. | In-universe unit-only rows are replaced by qualified adjusted NAV evidence or explicitly approved research `acc_nav` evidence, with manifest/checker coverage and no silent exclusions. |
| `qdii_universe_missing_nav` | Credibility checker lists frozen-universe missing NAV codes `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`; allowlist policy marks them as `universe_missing_nav` / `missing_nav_file`. | Frozen-universe membership has no local NAV file, so universe coverage is incomplete and cannot support return construction or silent eligibility. | Read-only gap inventory, policy consistency checks, and future explicit source/backfill design after source approval. | Do not drop the codes from the universe, infer returns, use keyword candidates as coverage, or approve backfill/write paths from this audit. | Each missing universe code has qualified NAV data with explicit basis metadata, policy validation, coverage tests, and reproducible checker evidence. |
| `acc_nav_research_only_not_adjusted` | Current positive `acc_nav` pilots are `012922`, `017641`, and `021842`; manifest rows have `has_acc_nav=true`, `has_adjusted_nav=false`, `return_basis=acc_nav_research_only`, and `production_allowed=false`. Eligibility warns `acc_nav_research_basis_only_not_adjusted_nav` and blocks impersonation. | `acc_nav` can be useful research evidence, but it is not an approved adjusted NAV source and does not close dividend/split/FX/NAV-lag/calendar/fund-rule gaps. | Maintain pilot rows as research-only fixtures and use read-only checks to prevent impersonation or production permission drift. | Do not write or describe `acc_nav` as `adjusted_nav`; do not use `acc_nav` pilots to clear `missing_adjusted_nav_source`, approve production returns, or expand allowlist scope without explicit future policy. | Research-basis expansion only after explicit policy approval; production-grade consideration still requires a separate approved adjusted NAV source contract and complete coverage proof. |
| `fund_rule_calendar_not_production` | Memory records fixture-level `fund_rule_calendar` support and diagnostics, but also states it is not a real QDII calendar and lacks fund-company announcements, sales-channel settlement rules, China+overseas combined holidays, quota limits, and NAV publication SLAs. | Fixture rules prove accounting behavior under supplied assumptions, not executable real-world QDII settlement or availability. | Design read-only calendar/fund-rule contract requirements and add fixture-level tests that reject missing or ambiguous rule provenance. | Do not route fixture calendar behavior into shadow/production, real trading timing, optimization, or return credibility claims. | A future real fund-rule/calendar evidence package with source provenance, effective dates, holiday sets, channel rules, quota/NAV-lag policy, and reproducible validation. |
| `portfolio_fixture_only_validation` | Portfolio validation MVP checks deterministic fixtures for cash, confirmed positions, pending subscription, pending redemption receivable, fees, daily return, trades, and `nav_basis_used`, while requiring `production_allowed=false` and `unit_nav_unadjusted_research_only` markers. | Expected-ledger fixtures validate accounting invariants only; they do not replay the full T engine with real data, prove adjusted/accumulated NAV completeness, or validate real QDII settlement. | Keep fixture validation read-only, strengthen invariant checks, and later define a production-grade portfolio baseline contract after NAV and calendar evidence improves. | Do not treat fixture success as production portfolio-return evidence, do not use it to change `buy_amount` / `daily_strategy`, and do not generate new `results/**` artifacts from this route. | A future reproducible portfolio validation package with qualified NAV basis, real fee/constraint/calendar evidence, input/output manifests, expected ledger coverage, and explicit gate re-evaluation. |

### Unit-Only And Missing NAV Gap Proof Design Next Step

- This docs-only closure defines a future read-only gap proof design for the `unit_only_degraded_nav` and `qdii_universe_missing_nav` data coverage blockers. It does not fetch NAV, write data, change allowlists or manifests, change checker logic, or move any row out of blocker status.
- The current 127 in-universe unit-only degraded NAV rows and the 6 `qdii_universe_missing_nav` rows are blocker evidence only. They are not usable backtest return evidence, total-return evidence, factor input evidence, optimization evidence, shadow evidence, or production evidence.
- The 127 in-universe unit-only rows can currently serve only as a remediation queue. The 16 manual identity rows are identity facts only. The remaining 111-row exact ASCII `QDII` split is a reproducible classification rule only, not NAV basis promotion, backfill approval, adjusted NAV evidence, or `acc_nav` approval.
- The 6 missing NAV rows must remain explicitly listed as `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`. They must not be silently deleted, removed from the frozen universe, hidden by coverage summaries, or replaced by keyword matches, `data\fund_names.json`, universe names, or any non-NAV metadata as if NAV coverage existed.
- A future row-level gap proof must include at least: frozen universe version and code list; row-level fund identity source; current NAV file status; current NAV basis status; reason for remediation inclusion; source-candidate eligibility status; explicit `adjusted_nav` / `acc_nav` / `unit_nav` / `missing_nav_file` basis distinction; no silent exclusions; manifest/checksum/config/command/commit evidence.
- Mandatory rejection rules: `unit_nav` must not be treated as adjusted or total-return evidence; the `acc_nav` pilot must not be generalized to all unit-only rows; the 16 manual identity rows must not be treated as backfill approval; the exact-`QDII` keyword split must not be treated as source truth; missing NAV rows must not be silently excluded; allowlist absence must not be treated as a deny/pass conclusion; any data coverage audit must not authorize factor mining, optimization, shadow mode, or production.
- Allowed next steps are limited to read-only row-level remediation ledger schema design, checker fixtures for no silent exclusion, checker fixtures proving unit-only rows cannot promote themselves, and source-candidate queue design after an adjusted NAV source contract exists.
- Promotion condition remains future-only: a row can only be reconsidered after row-level identity, qualified NAV source, basis metadata, coverage proof, policy decision, and manifest/checker evidence are all closed, followed by explicit gate re-evaluation. This round does not move any row out of blocker status.
- The gate remains `BACKTEST_CREDIBILITY_BLOCKED`; eligibility remains `BACKTEST_ELIGIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Unit-Only And Missing NAV Read-Only Test Closure

- This closure adds fixture coverage for the two minimal proof gaps from the prior docs-only design. It changes only `tests\test_backtest_credibility.py` and this memory note; it does not change checker logic, `data/**`, `results/**`, allowlist policy, manifest rows, pilot NAV CSVs, fetch/backfill paths, factor mining, optimization, shadow mode, production wiring, `buy_amount`, `daily_strategy`, `api/**`, or core trading paths.
- `test_frozen_universe_missing_nav_cannot_be_silently_excluded_without_policy` constructs a frozen-universe code with no NAV file and no policy row, and asserts the credibility gate still counts the code, reports the missing NAV code, keeps `qdii_universe_missing_nav`, and remains `BACKTEST_CREDIBILITY_BLOCKED` with all permission flags false.
- `test_in_universe_unit_only_manual_qdii_without_allowlist_cannot_promote` constructs an in-universe unit-only row using a manual-identity code, an exact `QDII` name, and no allowlist row. It asserts the row remains unit-only degraded, does not become `acc_nav` / `adjusted_nav`, does not create production evidence, keeps blockers, and leaves all permission flags false.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Finite Trust Base And Traceable Backtest Design

- Backtest credibility must not depend on an LLM judgment or on a checker self-certifying its own correctness. The intended trust chain is finite: written contract -> small read-only checker -> golden and misuse fixtures -> narrow tests -> human review -> gate output.
- The recursion stops at a finite trust base, not at another higher-level checker. Checker credibility comes from deterministic code that is small enough to review, fixture cases with hand-checkable expected answers, negative tests for known misuse paths, and reproducible commands. Do not create an endless checker-of-checker chain.
- Gate checkers must stay read-only and deterministic: no network fetch, no backfill, no `data/**` or `results/**` writes, no strategy execution for performance claims, no LLM calls, and no hidden state mutation. The same input files, config, command, and commit must produce the same status, blockers, counts, warnings, allowed actions, and forbidden actions.
- Every material blocker should have a three-part proof surface: a docs contract that defines the rule, checker logic that implements the rule, and fixture tests that prove both the expected path and the dangerous misuse path. Examples include `acc_nav` impersonating `adjusted_nav`, unit NAV claiming production return basis, missing universe NAV disappearing silently, or `production_allowed=true` appearing under a blocked gate.
- A persuasive backtest result must be an auditable artifact, not just a return number. It should carry the full evidence chain: universe version and inclusion/exclusion reasons; data source identity and field semantics; raw/derived file checksums; NAV basis per fund; return basis and degraded markers; signal date, visible date, valuation date, publication date, execution date, confirmation date, and settlement date; fee, slippage, quota, suspension, and calendar assumptions; portfolio ledger; benchmark and cash-flow attribution; config, command, commit, and output manifest.
- The framework should separate layers rather than compress them into one backtest function: source contract and ingestion; NAV basis classification; universe and policy reconciliation; signal eligibility; execution and settlement modeling; portfolio ledger construction; performance attribution; reproducibility manifest; gate and promotion review. A later layer must not silently repair or reinterpret evidence missing from an earlier layer.
- Result credibility is progressive. A blocked gate can still be credible if it clearly explains missing evidence and prevents misuse. A research-only result can be credible only within its declared basis, timing, and fixture limits. A production-grade result requires qualified NAV basis, real fund rules/calendars, fee and constraint coverage, manifests, ledger validation, benchmark/cash-flow attribution, and explicit gate re-evaluation.
- Current project state remains inside the blocked finite-trust-base buildout. The right next review is a narrow Gate Checker Credibility Review MVP over `scripts\check_backtest_credibility.py`, `scripts\check_backtest_eligibility.py`, and their fixtures: confirm they are read-only, deterministic, contract-aligned, negative-test covered, and explainable. This review must not unlock factor mining, optimization, shadow mode, production, or any allowed flag by itself.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Gate Checker Trust Base Audit

- This audit checked the gate checker trust base for `scripts\check_backtest_credibility.py`, `scripts\check_backtest_eligibility.py`, `scripts\check_nav_basis_coverage.py`, and `scripts\audit_unit_only_universe_split_rule.py`. It did not unlock a gate, run a backtest, fetch/backfill data, write `data/**` or `results/**`, update an allowlist, update the NAV manifest, or modify pilot NAV CSVs.
- Checker logic remains unchanged. The only code changes are fixture tests that pin finite-trust-base behavior: deterministic repeated credibility summaries for the same local fixture, and explainable blocked eligibility output containing blockers, counts, missing code lists, forbidden actions, evidence requirements, and all false permission flags.
- The read-only audit found no checker logic defect requiring a production code change. The checker CLIs expose input path and format flags only, print to stdout, and do not provide output paths, mkdir/write flows, fetch/backfill/network/LLM calls, strategy execution, factor mining, optimization, shadow, or production paths.
- Contract alignment is covered by docs, checker logic, and negative fixtures: `unit_nav` / legacy `nav` cannot promote, `acc_nav` remains research-only and cannot impersonate `adjusted_nav`, missing frozen-universe NAV cannot disappear silently, unknown NAV bases block, and `production_allowed=true` is itself a blocker.
- This round is not an independent human review closure. Its evidence may only be described as an execution-window read-only review statement plus automated fixture/test evidence. `human review` remains a pending step in the promotion chain and must not be counted as completed by this audit.
- Current output remains intentionally blocked and explainable: `BACKTEST_CREDIBILITY_BLOCKED` and `BACKTEST_ELIGIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Human Review Pending For Gate Checker Trust Base

- A real human review record is still pending for the gate checker trust base. At minimum, it must record reviewer identity or review owner, review date, exact commit or working tree scope, reviewed files, checklist items, findings or no findings, and an explicit statement that the gate remains blocked and no flags are unlocked.
- Until that record exists, the project must not claim that human review or artificial/manual audit has been completed, and must not use this audit to unlock factor mining, optimization, shadow mode, production, or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

Human review record template for future manual audit only:

```yaml
review_status: pending / complete / rejected
reviewer:
review_date:
commit_or_worktree_scope:
reviewed_files:
commands_reviewed:
checklist:
  - read_only_no_write_paths:
  - deterministic_same_input_same_output:
  - no_network_fetch_backfill_llm:
  - no_data_results_allowlist_manifest_mutation:
  - nav_basis_contract_alignment:
  - blocker_output_explainable:
  - permission_flags_remain_false:
  - negative_fixtures_cover_known_misuse:
findings:
decision:
explicit_non_promotion_statement:
```

- An empty template or `review_status: pending` template is not human review closure and must not be treated as signoff.
- Missing any required review item means signoff is incomplete: `reviewer`, `review_date`, `commit_or_worktree_scope`, `reviewed_files`, `commands_reviewed`, `checklist`, `findings`, `decision`, and `explicit_non_promotion_statement` must all be filled before a future record can be considered complete.
- Even a future `review_status: complete` record can only support the gate checker trust base. It does not automatically prove backtest results credible and does not automatically unlock factor mining, optimization, shadow mode, production, or any permission flag.

### Backtest Result Artifact Contract

- A credible backtest result is not a return number or a summary metrics table. It is a set of auditable artifacts that lets a reviewer reconstruct what strategy ran, what data was visible, how orders and ledger values were produced, and what gate state existed at run time.
- Each future credible result must record at least: `strategy_id` / `strategy_version`; `command`; config path plus config checksum; code commit plus dirty worktree state; input universe version plus inclusion/exclusion reasons; source identity for each data source; raw input file paths plus checksums; NAV basis per fund as `unit_nav`, `acc_nav`, `adjusted_nav`, or `unknown`; return basis plus degraded/research-only marker; `signal_date`, `visible_date`, `valuation_date`, `publication_date`, `execution_date`, `confirmation_date`, and `settlement_date`; fund rule calendar / QDII calendar evidence; fee, slippage, quota, and suspension assumptions; portfolio ledger path/checksum; trades/orders path/checksum; benchmark and cash-flow attribution basis; metrics path/checksum; stdout/stderr/log path/checksum; gate status snapshot and blockers at run time; and explicit permissions snapshot for `factor_mining_allowed`, `optimization_allowed`, `shadow_allowed`, and `production_allowed`.
- Rejection rules: missing NAV basis cannot be credible; missing timing basis cannot be credible; missing ledger or input checksums cannot be credible; summary metrics alone cannot be credible; research-only or degraded basis must not impersonate production-grade evidence; while the gate is blocked, results must not be used for factor mining, optimization, shadow mode, production, or any permission expansion.
- Promotion condition: only a future evidence package with closed source identity, NAV basis, calendar, fee/constraint, ledger, manifest, checker, and human review evidence may enter future gate re-evaluation. This artifact contract by itself does not unlock factor mining, optimization, shadow mode, production, or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Backtest Result Artifact Checker MVP

- `scripts\check_backtest_result_artifact.py` is a minimal read-only artifact contract checker. It accepts only a manifest JSON path and `--format json/table`, reads that local JSON, prints a summary to stdout, and has no output path, mkdir/write flow, fetch/backfill/network/LLM call, real backtest run, factor mining, optimization, shadow, or production path.
- The checker validates contract shape only: required strategy, command, config checksum, commit/dirty state, universe, source identity, raw input checksums, per-fund NAV basis, return basis, timing dates, calendar evidence, fee/constraint assumptions, ledger, trades/orders, benchmark/cash-flow attribution, metrics/log checksums, gate snapshot, blockers, and all false permission flags.
- Rejection fixtures in `tests\test_backtest_result_artifact.py` use only `tmp_path` JSON manifests and cover summary-metrics-only manifests, missing ledger/checksums, unknown NAV basis, missing timing basis, permission flag drift, and research-only/degraded basis not becoming production-grade credible.
- A complete contract-shaped fixture can only return `BACKTEST_RESULT_ARTIFACT_CONTRACT_ONLY`; rejected fixtures return `BACKTEST_RESULT_ARTIFACT_REJECTED`. Neither status proves real backtest credibility or unlocks factor mining, optimization, shadow mode, production, or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Backtest Credibility Current TODO

- Current uncommitted working-tree state includes the verified Backtest Result Artifact Checker MVP files `scripts\check_backtest_result_artifact.py` and `tests\test_backtest_result_artifact.py`, plus this memory file. They remain unstaged/uncommitted and must be handled narrowly if a future commit is requested.
- Narrow verification reported for the artifact checker MVP: `python -m py_compile scripts\check_backtest_result_artifact.py` passed; `python -m pytest tests\test_backtest_result_artifact.py` passed with `8 passed` and only a pytest cache permission warning; `git diff --check -- scripts\check_backtest_result_artifact.py tests\test_backtest_result_artifact.py docs\project_memory.md` passed with only the existing LF/CRLF notice for this memory file.
- The next smallest gap is not a real backtest. It is a fixture-level contract sample or golden JSON schema note that documents the accepted manifest shape for `scripts\check_backtest_result_artifact.py`, still using only local fixtures and not writing real `results/**`.
- Human review remains pending and separate. The artifact checker MVP and its tests can support the finite trust base, but they do not complete the human review template, prove any real backtest result credible, or unlock factor mining, optimization, shadow mode, production, or any permission flag.
- Do not run or authorize fetch/backfill/pipeline/market/LLM/news jobs, real backtests, factor mining, optimization, shadow mode, production, or writes to `data/**`, `results/**`, allowlist, manifest, or pilot NAV CSV from this TODO.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### T-Trading Cost And Constraint Foundation

- `run_t_trading` now keeps lot-level T positions: each buy creates a FIFO lot with `buy_date`, `shares`, `cost_basis`, and `nav`.
- T sells consume lots FIFO. If short-redemption modeling is enabled, lots held for fewer than the configured `short_redemption_days` use `short_redemption_cost_bps`; older lots use ordinary `redeem_cost_bps`.
- `run_t_trading` remains backward compatible: short-redemption fees are disabled unless `short_redemption_days > 0` and `short_redemption_cost_bps` is provided.
- `run_t_trading` can take per-fund redeem suspension dates. A sell signal on a suspended execution date is skipped, the pending signal is removed, and diagnostics record `reason=redeem_suspended`.
- `run_t_trading` can take per-fund purchase suspension dates through `purchase_suspensions` or `buy_suspensions`. A buy signal on a suspended execution date is skipped, the pending signal is removed, diagnostics record `reason=purchase_suspended`, and sell signals are not blocked by purchase suspension.
- `run_t_trading` supports `min_redeem_amount` and `min_redeem_shares`. If the execution-day sell amount or sell shares are below the configured threshold, the sell is skipped and diagnostics record `below_min_redeem_amount` or `below_min_redeem_shares`.
- `run_t_trading` supports optional `fee_schedule` for subscribe/redeem fees: rows match fund, side, execution date, gross subscribe amount or FIFO lot holding days; amount/holding-day tiers and effective dates are half-open; `fixed_fee` is supported; no-match rows fall back to scalar fees.
- T `DayResult.diagnostics["assumptions"]` records `next_nav_execution`, `cost_bps`, `redeem_cost_bps`, short-redemption settings, whether `fee_schedule` is enabled, whether redeem constraints are enabled, whether purchase restrictions are enabled, and whether minimum redeem constraints are enabled.
- Current T-side foundation includes signal/execution date separation, FIFO lots, short-redemption fees, subscribe/redeem suspensions, minimum redeem amount/share checks, `fee_schedule`, and diagnostics assumptions.
- These purchase, redeem, minimum-redeem, and fee-schedule rules are research/backtest execution constraints only. Calendar-day confirmation/settlement lag is documented separately under Settlement Lag Foundation. This is still a minimal research backtest foundation; it does not yet model QDII quota limits, real business-day/QDII settlement calendars, complete real fee-table coverage, adjusted/accumulated NAV backfill, and it does not approve production, shadow mode, parameter optimization, or real trading wiring.

## Current Research Route After T Constraint Foundation

- As of 2026-07-08, local `master` is at `906af5b Document backtest eligibility checker`; `origin/master` is at `3da22ac Add backtest eligibility checker`, so local is ahead by one docs-only memory commit until the next push. Earlier sync notes that stop at `8bc44ec`, `f9644e8`, `271dd7f`, `a5be08d`, `b23de72`, `06a6f97`, `662bb6f`, `b7bd04f`, `5d5cde5`, `6c24e693`, `42e9369`, `e9d717a`, `3611fae`, `7dcb2e9`, `16542af`, `bd1e636`, or `f94f5e5` are stale.
- The T-trading cost/constraint foundation remains research/backtest infrastructure only. It does not approve production, shadow mode, parameter optimization, or real trading wiring.
- The unit-only universe split rule is now documented as a docs-only decision package. The next step is only an optional minimal read-only audit script design if repeatable checker output is needed; otherwise keep document governance unchanged.
- Remaining high-priority integrity work is adjusted/accumulated NAV data coverage, real fund constraint coverage, real business-day/QDII fund-rule settlement calendars, locked baselines, and portfolio-level validation.
- DCA historical backtests now accept date-aligned `purchase_constraints` in `run_strategy` and `run_backtest`; default `purchase_constraints=None` preserves old unconstrained behavior.
- Historical constraints apply `purchase_status`, `daily_purchase_limit`, cash budget, and `min_purchase_amount` in that order after the model amount is produced.
- Latest recommendation output has `cap_latest_amount_by_purchase_limit` and `purchase_execution_status`, but this only covers the latest row and does not make historical backtests constrained.
- Minimal historical purchase-constraint input should be a `purchase_constraints` DataFrame aligned by `date` and `fund_code`, with `purchase_status`, `min_purchase_amount`, `daily_purchase_limit`, and optional metadata such as `source` and `report_date`.
- Before parameter optimization, lock NAV basis, signal/execution timing, fees, trading constraints, cash flows, benchmark, capital scale, and output metrics.
- Future optimization must use walk-forward, holdout, rolling-window, and sensitivity-grid checks, preferring stable parameter regions over a single best historical point.
- DCA optimization should focus on amount mapping; T optimization may only study research-only add/reduce triggers; fund-selection optimization may only study pool eligibility and candidate weights.
- All optimization conclusions default to research-only and must not enter `buy_amount`, shadow mode, or production. No parameter optimization, factor mining, shadow mode, or production wiring is allowed from the current foundation.

### NAV Basis Integrity

- Current main data flow treats `nav` as unit NAV, not accumulated NAV or confirmed adjusted NAV.
- `fetch_fund_nav_from_akshare` uses AkShare `indicator="单位净值走势"` and renames `单位净值` to `nav`.
- `data/raw/fund/nav` is the local raw/legacy unit-NAV layer; current Git tracked file count there is 0. Legacy local files may contain `date`, `nav`, and `daily_return`, but they do not provide confirmed `nav_type`, `acc_nav`, or `adjusted_nav` coverage.
- The only tracked accumulated-NAV samples are the force-add pilot files under `data/historical/nav`: `012922.csv`, `017641.csv`, and `021842.csv`. They contain `date`, `nav`, `unit_nav`, `daily_return_pct`, and `acc_nav`; they do not contain `adjusted_nav`, and `nav == unit_nav`.
- `docs/raw_data_dictionary.md` must not describe fund `nav` as adjusted unless the source and transform are confirmed. Current code should be documented as unit NAV / unconfirmed adjusted basis.
- Execution-layer trade shares should continue to use `unit_nav`.
- Research metrics such as return, drawdown, momentum, IC, and TFR should prefer `adjusted_nav`, then `acc_nav`, and only fall back to `unit_nav` with a `unit_nav_unadjusted` marker.
- Until fixed, historical backtests and research outputs are `unit_nav_unadjusted_research_only`, especially for dividend-paying funds where returns, drawdowns, IC, TFR, and DCA/T conclusions can be distorted.

### QDII NAV Basis Coverage Metadata MVP

- Current local closure adds an explicit research/backtest-only NAV basis coverage contract for the three tracked pilot NAV files and the QDII cross-market research loader.
- `docs/nav_historical_manifest.csv` now records `adjusted_nav_complete_positive`, `nav_basis_used`, `return_basis_candidate`, `return_basis`, `research_only`, `production_allowed`, `degraded`, and `degraded_reason`.
- The current pilot files have complete positive `acc_nav` and no `adjusted_nav`, so they are marked `nav_basis_used=acc_nav`, `return_basis=acc_nav_research_only`, `production_allowed=false`, `degraded=true`, and `degraded_reason=missing_adjusted_nav`.
- QDII research `load_nav_wide()` now carries `nav_basis_by_code`, `return_basis_by_code`, basis counts, and degraded markers in metadata/inventory notes. Forward-return panels use the selected research basis from that loader, but this remains research-only.
- Unit-only or legacy-`nav` files must be marked `unit_nav_unadjusted_research_only` and degraded. They must not be wrapped as adjusted returns or production-grade return evidence.
- `acc_nav` is not `adjusted_nav`. Complete `acc_nav` coverage can support an `acc_nav_research_only` basis, but it does not close real dividend, split, FX, cross-market NAV lag, real holiday calendar, fund-company rule, or sales-channel rule gaps.
- Execution price and trade-share math remain unit NAV. This metadata contract does not change settlement calendars, portfolio pending semantics, DCA sizing, T-trading execution, `daily_strategy`, shadow mode, production trading, factor mining, or parameter optimization.
- No real network fetch, `data/**` backfill, or `results/**` research output is implied by this closure.

### NAV Basis Coverage Inventory MVP

- `scripts\check_nav_basis_coverage.py` is a default read-only NAV basis coverage inventory checker. It reads the manifest, local NAV CSV directory, optional QDII/fund universe metadata, and optional fund names, then prints table/CSV/JSON to stdout.
- The checker is not a real backfill, not production return validation, not a network job, and not a data/output writer. It must not create directories or write `data/**` or `results/**`.
- The checker reconciles manifest-only, file-only, universe-only, and overlapping sources. It must not miss ignored local `data\historical\nav` files merely because the tracked manifest covers only the three pilots.
- All coverage rows keep `research_only=true` and `production_allowed=false`. Complete positive `adjusted_nav` can only be an `adjusted_nav_research_candidate`, not production approval.
- Current local data has no approved production `adjusted_nav` source.
- `acc_nav` remains distinct from `adjusted_nav`. Complete positive `acc_nav` can support `acc_nav_research_only`, but it does not close real dividend, split, FX, cross-market NAV publication lag, combined China/overseas holiday, fund-company calendar, or sales-channel rule gaps.
- Unit-only or legacy-`nav` files remain degraded `unit_nav_unadjusted_research_only`. Missing local NAV files are degraded with `missing_nav_file`.
- This closure does not affect `buy_amount`, DCA sizing, T-trading, `daily_strategy`, shadow mode, production trading, `api/**`, `data/**`, `results/**`, factor mining, or parameter optimization.

### Acc NAV Backfill Guard / Allowlist MVP

- Current local closure adds a guard / allowlist MVP for future accumulated-NAV backfill dry-run evaluation only.
- `docs\qdii_nav_backfill_allowlist.csv` is the machine-readable policy. It deliberately lists only the MVP decision rows: approved pilots, one out-of-universe observed candidate, and the six frozen-universe missing-NAV blockers.
- `scripts\check_acc_nav_backfill_guard.py` reads the allowlist and reuses `scripts\check_nav_basis_coverage.py` coverage rows, then prints a guard summary to stdout. It does not provide `--write`, does not run `scripts\backfill_acc_nav.py`, does not fetch network data, does not create directories, and does not write `data\**` or `results\**`.
- The frozen QDII universe is the current local `data\historical\funds_universe.csv` universe. Keyword and broad 港股/恒生/互联 hits are observation/candidate evidence only and must not automatically enter the approved universe.
- `012922` and `021842` are the only current `approved_acc_nav_pilot` rows with `approved_for_backfill_dry_run=true`. They are complete positive `acc_nav` inside the frozen universe, but they remain `acc_nav_research_only`, not `adjusted_nav` and not production-grade return evidence.
- `017641` is kept as `out_of_universe_candidate`: complete positive `acc_nav`, observed by QDII/keyword evidence, but not silently added to the frozen universe and not approved for dry-run backfill requests.
- `026207`, `026247`, `026292`, `026439`, `026647`, and `026704` are explicit `universe_missing_nav` blockers. Guard output must list them with `missing_nav_file`; missing universe NAV rows must not pass silently.
- `approved_for_production` remains `false` for every policy row. Coverage `production_allowed=true`, requested codes outside the approved dry-run allowlist, production-grade claims when `adjusted_nav` complete coverage is zero, or unit-only NAV mislabeled as `acc_nav` / `adjusted_nav` must fail the guard.
- `scripts\backfill_acc_nav.py` also enforces the allowlist policy before any fetch/write path. It no longer has implicit default fetch codes; fetch/write requires explicit `--codes`.
- `scripts\backfill_acc_nav.py --policy-only` is a no-network / no-write preflight that may run without `--codes` to print overall policy summary, or with `--codes` to validate only requested codes.
- Current coverage still has no approved production `adjusted_nav` source. This closure does not approve production returns, real backfill, shadow mode, DCA sizing changes, T-trading changes, `daily_strategy`, `api/**`, `core/trading/**`, factor mining, or parameter optimization.

### Backtest Credibility Gate MVP

- `scripts\check_backtest_credibility.py` is a read-only gate for whether current local backtest return evidence is credible enough to trust. It is not a production release gate, not a backfill, not a network job, and not a writer for `data\**` or `results\**`.
- The gate reuses `scripts\check_nav_basis_coverage.py` coverage rows and `scripts\check_acc_nav_backfill_guard.py` allowlist / guard policy. It must not call AkShare, `fetch_fund_nav_from_akshare()`, `scripts\backfill_acc_nav.py`, factor mining, shadow, production, optimization, or trading paths.
- Output is stdout only, in table or JSON format. Summary fields include local code counts, universe counts, missing-NAV counts, complete adjusted/acc NAV counts, unit-only degraded counts, production-allowed count, research-only count, QDII missing universe NAV codes, approved acc-NAV pilots, out-of-universe candidates, blockers, and status.
- Any `production_allowed=true` row is a blocker and yields `BACKTEST_CREDIBILITY_BLOCKED`. If complete positive `adjusted_nav` coverage is zero, the gate adds `missing_adjusted_nav_source`.
- Unit-only / legacy NAV rows and frozen-universe missing-NAV rows are blockers. Complete `acc_nav` can improve research evidence but still does not pass production when `adjusted_nav` is missing.
- With only research-only complete adjusted candidates and no blockers, the gate may report `RESEARCH_ONLY`; it still never emits or implies a production pass.
- Current local coverage is still not production-grade return evidence. This closure does not affect `buy_amount`, DCA sizing, T-trading, `daily_strategy`, `api/**`, `core/trading/**`, real backfill, `data/**`, `results/**`, factor mining, parameter optimization, shadow mode, or production trading.

### NAV And DCA Constraint Foundations

- NAV integrity foundation is partially complete: unified validation, `NavSelection`, return-basis selection, and `unit_nav_unadjusted` fallback marking are in place.
- Current raw NAV is still mostly `unit_nav`; `adjusted_nav` is not provided, and `acc_nav` coverage is limited to the three tracked pilot samples, so many historical studies still fall back to `unit_nav_unadjusted`.
- DCA historical `purchase_constraints` has basic wiring in `run_strategy` and `run_backtest`; default `purchase_constraints=None` keeps old behavior.
- Historical constraint order is fixed: `model_amount -> purchase_status -> daily_purchase_limit -> cash_budget -> min_purchase_amount`.
- Latest-only `purchase_execution_status` still serves only the latest recommendation and does not represent historical backtests.
- `fee_schedule` minimum implementation is complete for T backtests: subscribe/redeem schedule rows, half-open tiers, effective dates, `fixed_fee`, and fallback to scalar fees.
- Portfolio validation read-only design is complete. Current validation can at most prove the `unit_nav_unadjusted_research_only` pipeline; credible portfolio-return validation must wait until NAV basis, fee handling, and constraints are more stable.
- This is still not production-ready: `adjusted_nav`, full `acc_nav` coverage, full real fee-table coverage, real business-day/QDII settlement calendars, QDII quota, and portfolio-level baseline validation are not complete.
- All optimization and factor mining remain research-only and must not enter `buy_amount`, shadow mode, or production.
- Next priority should not be factor mining, parameter optimization, shadow mode, or production trading. If work continues from this closure, start with either real business-day/fund-rule settlement calendar design or portfolio-level validation design.

### Acc NAV Small Batch Backfill Boundary

- `scripts\backfill_acc_nav.py` is the controlled small-batch accumulated-NAV entry. It defaults to dry-run and writes only when `--write` is explicitly supplied.
- The entry is now gated by `docs\qdii_nav_backfill_allowlist.csv` before any fetch or write. `--codes` must be explicit for fetch/write; there is no default implicit fetch list.
- `012922` and `021842` are dry-run approved pilots only. `017641` is an observed candidate and must not enter the fetch path unless a future explicit policy update approves it.
- `--policy-only` performs allowlist/requested-code/coverage preflight only. It does not fetch, create directories, or write `data\**` / `results\**`.
- Write target is limited to `data\historical\nav\{code}.csv`; it does not synchronize `data\raw\fund\nav` and must not write `results\**`.
- The entry reuses `core.data_fetcher.fetch_fund_nav_from_akshare()` and requires `date`, `nav`, `unit_nav`, complete positive `acc_nav`, unique ascending dates, `nav == unit_nav`, and fetched row count not below any existing file.
- It must not create `adjusted_nav`, generate `daily_return`, or synthesize `acc_nav` from `unit_nav` without the fetcher marking the cumulative NAV source.

### Acc NAV Pilot Version Strategy

- The three accumulated-NAV pilot CSVs were force-add tracked despite the broader `data/historical/` ignore rule: `data/historical/nav/012922.csv`, `data/historical/nav/017641.csv`, and `data/historical/nav/021842.csv`.
- Pilot verification passed for all three files: `012922` has 1045 rows, `021842` has 469 rows, and `017641` has 769 rows; each has latest date 2026-07-03 and complete positive `acc_nav`.
- Pilot columns are `date`, `nav`, `unit_nav`, `daily_return_pct`, and `acc_nav`; there is no `adjusted_nav`, and `nav == unit_nav`.
- `data/historical/nav` remains ignored as a whole. The pilot files are tracked exceptions used as schema/regression samples, not evidence that full historical NAV has been committed.
- Default long-term strategy: do not put full `data/historical/nav` into ordinary Git. Keep full NAV data ignored and manage it with manifest/checksum records plus rerunnable scripts.
- `docs/nav_historical_manifest.csv` and `scripts/build_nav_manifest.py` are the pilot NAV manifest/checksum closure. They cover only the three tracked pilot CSVs and `python scripts\build_nav_manifest.py --check` is the fixed local check for accidental pilot data drift.
- `scripts\run_tests.py --check-nav-manifest` is the local test-runner entry for the same fixed manifest check. It calls `python scripts\build_nav_manifest.py --check` and does not change the default pytest path or other test commands.
- This pilot state is not a full 1979/1982 NAV backfill and is not production return evidence. It only improves limited accumulated-NAV coverage for research validation.
- The research boundary remains intact: any output that falls back to unit NAV must stay marked `unit_nav_unadjusted_research_only`, and the pilot `acc_nav` samples do not approve production, shadow mode, parameter optimization, or real trading wiring.

### Recent Closed Work

- `906af5b Document backtest eligibility checker`: recorded the Backtest Eligibility Checker MVP in project memory; docs-only, no checker logic/test/data/results/allowlist/manifest change, and no gate unlock.
- `3da22ac Add backtest eligibility checker`: added the read-only eligibility checker and unit tests; real current status is expected to remain `BACKTEST_ELIGIBILITY_BLOCKED` under the broader `BACKTEST_CREDIBILITY_BLOCKED` gate.
- `8bc44ec Document backtest evidence layer matrix`: documented evidence-layer and module-gate boundaries while keeping factor mining, optimization, shadow mode, and production disabled.
- `f9644e8 Add unit-only universe split audit`: added the unit-only universe split audit path without converting unit-only or `acc_nav` evidence into production-grade return evidence.
- `271dd7f Update memory for unit-only split rule next step`: updated project memory to point the next work at reproducible rule design after the 16 manual-identity rows and before any allowlist or row-level decision record.
- `a5be08d Document pending rule for unit-only universe split`: recorded that the asserted 60/51 split is not locally reproducible, that the 16-row manual-identity set and 111-row remaining pool are the current reproducible facts, and that a rule-design pass must precede any 51-row decision record.
- `b23de72 Document unit-only NAV queue and opacity rejection`: documented the 127-row in-universe unit-only remediation queue and the opacity-rejection principle; only `docs\project_memory.md` changed.
- `06a6f97 Update project memory after NAV credibility governance`: refreshed project memory after NAV credibility governance work while preserving the blocked gate and all false allowed flags.
- `662bb6f Document adjusted NAV source contract`: added a short docs-only adjusted-NAV source contract note; no schema, parser, fixture, test, data source, backfill, or gate logic was added.
- `8bb61ca Document adjusted NAV source feasibility`: recorded that no trusted or approved local `adjusted_nav` source exists and that the three complete `acc_nav` samples remain research-only.
- `e7ba981 Document unit-only NAV remediation stratification`: documented the 1977 unit-only degraded NAV split into 127 in-universe remediation rows and 1850 out-of-universe legacy observed rows.
- `550898d Document frozen-universe missing NAV triage`: recorded reason/notes-only policy triage for the six frozen-universe missing-NAV rows while preserving status and approval flags.
- `6d9f966 Document backtest credibility blocker taxonomy`: documented the legacy blockers, detailed blockers, coverage snapshot, and policy boundary after the blocker taxonomy MVP.
- `b7bd04f Add backtest credibility blocker taxonomy`: added detailed remediation blockers for adjusted-NAV source absence, acc-NAV research-only status, in-universe unit-only remediation, out-of-universe unit-only legacy observation, and frozen-universe missing-NAV policy while preserving the legacy blocked gate status.
- `5d5cde5 Add backtest credibility gate for NAV return basis`: added a read-only backtest credibility gate that reports current local return evidence as `BACKTEST_CREDIBILITY_BLOCKED` and explicitly keeps factor mining, optimization, shadow mode, and production disabled.
- `6c24e693 Gate acc NAV backfill with allowlist policy`: `scripts\backfill_acc_nav.py` now requires explicit `--codes` before any fetch/write path, supports no-network/no-write `--policy-only`, and enforces `docs\qdii_nav_backfill_allowlist.csv` before fetch or write.
- `c60ac8a Add acc NAV backfill guard allowlist MVP`: added the QDII accumulated-NAV allowlist policy and read-only guard summary for future dry-run eligibility; no production approval or real backfill.
- `6ef2ac0 Add read-only NAV basis coverage inventory`: added stdout-only NAV basis coverage inventory across manifest, NAV directory, universe, and fund names.
- `7bc85f0 Add QDII NAV basis metadata contract`: added NAV basis/degraded/research-only metadata for manifest and QDII research loader; QDII research defaults to dry-run and requires `--write` for outputs.
- `2928254 Add QDII fixture calendar contract for backtests`: added fixture-level QDII/fund rule calendar support for research/backtests only.
- `5c7d7f4 Enforce portfolio fee attribution invariant`: enforced explicit fixture fee attribution so `fees == subscribe_fee + redeem_fee + short_redemption_fee` for new portfolio validation scenarios.
- `71a70d7 Add deterministic portfolio accounting baseline fixtures`: expanded portfolio validation fixtures for deterministic expected-ledger accounting coverage.
- `bffc980 Add accumulated NAV fetch support`: `fetch_fund_nav_from_akshare()` now returns `date`, `nav`, and `unit_nav`; `nav == unit_nav`; `daily_return_pct` is optional; `acc_nav` is included only when AkShare cumulative NAV has complete positive coverage; failures or partial coverage fall back to unit-only without creating `adjusted_nav`.
- `0930c63 Expose read-only portfolio validation frontend`: the frontend consumes `/api/factor_sources` for source counts with local fallback, and exposes `/api/trades` plus `/api/portfolio_nav` only in a read-only research panel. The panel is not production return evidence and must not affect `buy_amount`, shadow mode, or production trading.
- `b1bba6b Add guarded accumulated NAV backfill entry`: `scripts\backfill_acc_nav.py` is the explicit dry-run/write-separated pilot backfill entry for `012922`, `021842`, and `017641`; it must not replace the old full raw backfill path or run as a silent full-data job.
- `3611fae Backfill accumulated NAV for pilot funds`: the three pilot CSVs under `data/historical/nav` were force-add tracked after validation; they remain exceptions inside an otherwise ignored data layer.
- `4d7de9f Document accumulated NAV data version strategy`: docs record the pilot-versus-full-data boundary, the force-add exception, and the default strategy of manifest/checksum plus rerunnable scripts rather than committing full NAV data.
- `e9d717a Add pilot NAV manifest checksum`: `docs/nav_historical_manifest.csv` and `scripts/build_nav_manifest.py` establish a rerunnable checksum manifest for the three tracked pilot CSVs; this is the current closure point for NAV pilot data integrity.
- `42e9369 Clarify NAV data documentation boundaries`: `docs/api_registry.md` and `docs/data_dictionary.md` record the pilot-manifest boundary without implying full historical NAV coverage or production return validation.
- Current local closure adds `scripts\run_tests.py --check-nav-manifest` as the test-runner entry for `python scripts\build_nav_manifest.py --check`; it is a local checksum guard only and does not affect `buy_amount`, shadow mode, or trading-side logic.
- These closures do not authorize full NAV ingestion into Git, production trading, shadow mode, parameter optimization, or claims of production-grade portfolio returns.

## GitHub Sync State

- Remote repository is `https://github.com/handlast/qdii-fund-strategy.git`.
- As of 2026-07-08, local `master` is at `906af5b Document backtest eligibility checker`; `origin/master` is at `3da22ac Add backtest eligibility checker`. Local is ahead by one docs-only memory commit.
- Earlier sync notes that stopped at `8bc44ec Document backtest evidence layer matrix`, `f9644e8 Add unit-only universe split audit`, `271dd7f Update memory for unit-only split rule next step`, `a5be08d Document pending rule for unit-only universe split`, `b23de72 Document unit-only NAV queue and opacity rejection`, `06a6f97 Update project memory after NAV credibility governance`, `662bb6f Document adjusted NAV source contract`, `b7bd04f Add backtest credibility blocker taxonomy`, `5d5cde5 Add backtest credibility gate for NAV return basis`, `6c24e693 Gate acc NAV backfill with allowlist policy`, `42e9369 Clarify NAV data documentation boundaries`, `e9d717a Add pilot NAV manifest checksum`, `3611fae Backfill accumulated NAV for pilot funds`, `7dcb2e9 Document fee schedule and validation route`, `16542af Add T trading fee schedule support`, `bd1e636 Add T trading purchase and redeem constraints`, or `f94f5e5 Document TFR research boundaries` are stale.
- GitHub authentication was completed with `gh auth login` as user `handlast`.
- The broader working tree still contains many pre-existing dirty and untracked files; future commits must stay narrow and must not use `git add -A`.

## Frontend API Exposure Audit

- `api/server.py` is the FastAPI backend for `api/static/app.js`. `tools/dashboard.py` is a separate zero-dependency dashboard with its own embedded frontend and should not be mixed into the FastAPI exposure audit unless explicitly merging dashboards.
- The FastAPI frontend already calls the main overview, NAV, daily signal, daily fetch, TFR, A-share state, policy batch, IC test, cache build, GP register, and backtest routes.
- Backend routes present but not directly exposed in `api/static/app.js` include several diagnostic or legacy endpoints: `/api/ga_ic_test`, legacy `/api/ic_test`, `/api/factor_cache/factors`, `/api/cache/status`, `/api/factor_cache/uncached`, and `/api/factor_cache/build_missing`.
- `/api/factor_sources` is front-end consumed only for factor source dropdown counts, with local fallback from `/api/factors` or `/api/ic/factors`; it must not change GA, IC, or factor calculation logic.
- Advanced IC evaluation POST routes `/api/ic/multi_period`, `/api/ic/quantile`, `/api/ic/group`, and `/api/ic/full_eval` exist, but the current frontend primarily uses the WebSocket `factor_eval` task plus `/api/ic/eval_results`; these direct REST routes are not exposed as standalone controls.
- Portfolio/trading read endpoints `/api/trades` and `/api/portfolio_nav` are exposed only in the read-only "组合验证 / 交易流水" frontend panel. The panel is research-only, can at most show `unit_nav_unadjusted_research_only`, is not production return evidence, and must not affect `buy_amount`, shadow mode, or production trading.
- Policy component endpoints `/api/policy/sector_trend`, `/api/policy/heatmap`, `/api/policy/report_sentiment`, and `/api/policy/events` are mostly superseded in the current frontend by `/api/policy/batch`; expose them only if a separate debug or drilldown panel is needed.
- Generic task REST routes `/api/tasks`, `/api/task/{task_id}`, and `/api/task/start/{task_name}` exist, while the frontend mostly uses `/ws/task` plus task-specific starters. A future task-center panel could expose them read-only first.
- Do not expose research, GA/GP, IC, or task-start endpoints as production recommendations. Any new frontend exposure must label research-only routes clearly and must not affect `buy_amount`, shadow mode, or production trading.

## Market And Macro Data

- `data\sp500_valuation.csv` was restored to a usable production file with latest date 2026-05-31, within the 95-day stale guard as of 2026-07-05.
- `data\sp500_breadth.csv` is usable only as a proxy, latest date 2026-07-02, within the 7-day stale guard as of 2026-07-05.
- The breadth source is `proxy_etf_rsp_spy`; never describe it as true S&P 500 constituent breadth.
- A-share raw CSV backfill is not full green. Treat it as partially backfilled unless revalidated.

## A-Share Market State

- A-share sidecar output exists under `data\factor\daily\a_share_market_state`.
- Official anchor for 2026-07-03:
  - `a_share_score = 66.12`
  - `a_share_regime = strong`
  - `top_style = 中证500`
  - component scores: trend 53.64, breadth 77.78, liquidity 73.31, style 76.41, risk 53.74
- A-share stock JSON coverage at validation time:
  - 683 total stock JSON files
  - 680 fresh to 2026-07-03
  - stale symbols: 000524 to 2026-06-23, 601369 to 2026-06-26, 688072 to 2026-06-26
- The A-share breadth used here is a local 683-stock sample proxy, not a production-grade full-market breadth source.

## Production Decision On A-Share State

- `a_share_market_state` remains a sidecar / environment note only.
- It must not change 012922 or 021842 buy amounts.
- It must not feed `score`, `execution_score`, `score_to_amount`, pause logic, or purchase-limit logic.
- It must not be described as a buy signal.
- Suggested wording:
  - `A股市场状态：strong（旁路观察；不改变本次买入金额；历史与 GP 验证未证明其可作为稳定买入信号）`

## A-Share Market State Read-Only Display

- Backend read-only display interfaces now exist:
  - `GET /api/a_share_market_state/latest`
  - `GET /api/research/a_share_market_state_gp`
- Confirmed implementation commit:
  - `779c8a7523f6548d431ccde32a0078ccf843c747`
- Memory-only follow-up commit:
  - `0a3543914552b55d422ce62a6b221ed24fc87e83`
- The daily signal page has a top-level `A股市场状态` card before `dailyKpi`.
- These interfaces and the frontend card are display-only. They are not trading signals and must not affect buy amounts.
- `GET /api/a_share_market_state/latest` must keep `is_trading_signal=false` and `affects_buy_amount=false`.
- `GET /api/research/a_share_market_state_gp` must keep `status=failed`, `reason=no_gp_rule`, `production_allowed=false`, `shadow_mode_allowed=false`, and `ga_allowed_now=false` unless a future explicit research cycle revalidates and the user approves changing the boundary.
- Do not rewrite the failed GP/GA result into trading advice, a buy/sell hint, a risk-on/risk-off recommendation, or a shadow-mode candidate.
- A-share market state remains outside shadow mode, production allocation, `daily_strategy` buy amount logic, and any 012922/021842 order-sizing path.

## Simple Daily Signal

- `GET /api/daily_signal/simple` is the read-only lazy daily summary endpoint.
- Confirmed implementation commit:
  - `4cbe9f41ca0d3b4407252167fb06d008cbe0ed4b`
- Memory-only follow-up commit:
  - `00e127803262a373741dc73608c3de1e609c182d`
- It gives one daily user-facing signal while keeping fund selection dynamic.
- Target scope is not hardcoded to 012922/021842.
- `actionable_funds` may only come from current holdings or explicitly configured daily funds in `core.config.FUNDS`.
- Current holdings should be read before configured daily funds, using positions data such as `positions.db`, holding CSV files, or position history.
- Existing `*_today_buy_amount.csv` and `*_latest_recommendation.csv` files are read only as signal outputs; the endpoint must not run fetch, backfill, daily pipeline, LLM/news, or any network flow.
- `dynamic_pool.json` and watchlist funds are observation-only. They may appear under `watchlist_funds`, but must not generate real `buy_amount` unless they are also held or explicitly configured for daily signals.
- A-share market state and GP/GA research results are context/warnings only.
- They must not affect `signal`, `action`, or `buy_amount`, and must not create trading advice.
- If there are no held funds and no configured daily funds, return no-action/unavailable instead of recommending a new fund.
- The UI card is for display only and must not imply automated trading.

## Current Product State

- The stable daily signal path is now considered functionally closed for daily use:
  - signals-only refresh entry exists
  - daily fetch signal boundaries are clarified
  - stale optional market data guards exist
  - configured fund signal args are centralized
  - simple daily summary API and UI card exist
- The A-share market-state product line is also considered closed at read-only sidecar scope:
  - official state JSON generation exists
  - latest state API exists
  - GP research API exists
  - daily signal page display exists
  - project memory records the no-trading boundary
- There is no current approval to connect A-share state, GP, or GA to live allocation, shadow mode, or buy amounts.
- The default next step is not more production wiring. If future work continues, it should start as research-only and stay separately scoped.

## Backtest Integrity And Fund Factor Plan

- Backtest framework integrity has priority over factor mining and parameter optimization. Do not treat any strategy return as reliable until signal timing, execution timing, NAV visibility, fee/slippage assumptions, cash-flow accounting, and baseline comparisons are audited.
- The intended high-level strategy structure is layered:
  - policy, official-news, and domestic industry signals route or select domestic fund pools;
  - overseas macro and market signals route or select QDII fund pools;
  - daily factors, NAV/K-line structure, and technical indicators may drive research-only T-trading signals;
  - fund manager, fund scale, holdings, style drift, concentration, fee, and long-horizon risk/return quality are slow fund-selection factors, not direct daily T triggers.
- Fund factors must be classified by usable frequency before integration:
  - slow factors: fund manager, fund company, scale, holdings, style drift, long-term drawdown control, fee, and peer-rank stability; use for fund quality and eligibility.
  - medium-speed factors: policy signals, official media confirmation, industry research, sector prosperity, overseas macro, FX, rates, credit spreads, VIX, and major overseas index trends; use for theme routing and fund-pool selection.
  - fast factors: NAV trend, moving averages, momentum, drawdown position, volatility, RSI, Bollinger position, MACD-style trend confirmation, consecutive up/down days, and unusual NAV moves; use only for daily signal or research-only T logic after timing checks.
- "Main force" style inputs must be converted into observable fund-appropriate proxies before research use. Valid proxy families include ETF volume/turnover, ETF premium/discount, ETF share changes, fund share changes, purchase/redemption status, QDII premium/limit state, and linked index/sector flow proxies. Do not use vague stock-style main-force labels as factors.
- CCTV/news/official-source inputs should be treated as source credibility, official confirmation, policy strength, affected industry, and implementation-probability features. They are not truth or buy/sell labels by themselves.
- Industry research reports may become research-only factors only after extraction records source, date, affected sector, direction, confidence, and publication lag. Research report views must be validated with coverage, IC, and out-of-sample stability before entering any selection logic.
- Daily signals may ingest factors only through explicit factor inputs with documented lag, polarity, missing-data behavior, and tests. DCA `execution_score` remains high-score-buy-more; T `t_score` remains low-score-buy/high-score-sell.
- Factor mining and parameter optimization should start only after a backtest integrity audit passes. The expected sequence is: audit backtest framework -> lock baselines -> build factor dictionary -> run coverage/IC/stability checks -> connect to research-only selection or T studies -> walk-forward/holdout validation -> research-only shadow observation -> explicit approval before any production connection.
- Optimization should look for stable parameter regions across time, funds, costs, and neighboring parameter values, not a single best historical point.

## Future Research Direction

- Do not reopen unified A-share market-state timing for all funds unless there is a new explicit research design.
- If the user asks for more A-share timing research, prefer a single-theme fund-pool study first, such as新能源 or 科技成长, with theme-specific factors.
- Future research should use fixed train/test boundaries, locked 2025-2026 sample-out data, de-duplicated fund share classes, and explicit cash-cushion attribution.
- Any future GP/GA experiment must remain research-only until a fixed, non-no-op candidate passes hardened gates before test tuning.
- Do not use the current `strong` state as a buy signal, risk-on instruction, or automatic DCA multiplier.

## Targeted Factor Routing

- TFR means identifying the asset, industry, or market where a factor is economically applicable first, then routing the factor only to the matching fund pool for validation.
- The TFR routing design window is complete:
  - `results\research\tfr_routing_matrix.md`
  - `results\research\tfr_routing_matrix.csv`
  - 19 routes, required columns present, and every `production_allowed` value is `false`.
- Current status: the TFR framework is a valid research design, but it is research-only. It is not approved for production trading, shadow mode, daily_strategy, buy amount changes, GP, or GA.
- A-share sector TFR conclusions:
  - 科技成长 and 金融/红利/周期 have sample-out direction and may enter research-only shadow observation.
  - 新能源 and 宽基/指数主题 are treated as in-sample or non-targeted noise for now; sample-out control checks did not prove the routed theme pool is clearly better than the full-market control.
  - 消费 and 医药 are low confidence because the usable pools are too small: 消费 23 funds, 医药 13 funds.
  - Do not continue 新能源 or 宽基/指数主题 as the next TFR production candidate without a new explicit research design.
- QDII cross-market TFR conclusions:
  - Research-only candidate factors: DXY 60D, USD/CNY level/change, US10Y/TIPS10Y, credit_spread, and crude_oil_vol_20d.
  - DXY 60D is mostly negative for 美国科技/纳指、全球成长、商品 QDII.
  - USD/CNY is directionally positive for 港股科技/港股互联网.
  - US10Y/TIPS10Y and yield_spread_us have direction for 港股科技 and 全球成长, but the economic interpretation is complex.
  - credit_spread, VIX, and crude_oil_vol are better treated as risk-pressure or reversal explanation variables than direct trading signals.
  - Proxy-heavy or sample-insufficient items must not be traded: sp500_breadth/RSP-SPY proxy breadth, SPY/QQQ/Nasdaq/local ETF/global growth proxies with train/test sign flips, sp500_valuation/CAPE/PE with too little test sample, and 港股科技 tests without a confirmed local HSTECH proxy.
- Production boundary: until a route passes portfolio-level backtest, research-only shadow observation, and explicit user approval, TFR must not affect `buy_amount`, `daily_strategy`, shadow mode, trading suggestions, or any 012922/021842 order-sizing path.

## TFR Observation History

- TFR observation history is complete as a research-only feature.
- Confirmed implementation commit:
  - `7410995 Add TFR observation history API`
- Backend interfaces:
  - `GET /api/tfr/daily_observation/history`
  - `GET /api/tfr/daily_observation?record=1`
- Snapshot path:
  - `results\research\tfr_observation_history\YYYY-MM-DD.json`
- Ordinary `GET /api/tfr/daily_observation` does not write snapshot files.
- Snapshot files contain only observation status and pending outcome fields.
- Snapshot files must not contain `buy_amount` or trading actions.
- Fixed production boundary:
  - `production_allowed=false`
  - `is_trading_signal=false`
  - `affects_buy_amount=false`
- The feature remains research-only and must not affect `daily_strategy`, `buy_amount`, trading advice, or any 012922/021842 order-sizing path.

## A-Share Fund Timing Research

- Expanded A-share fund pool validation found only weak full-sample direction and no reliable 2025-2026 out-of-sample edge.
- Sample-out 2025-2026 theme-equal validation failed:
  - 5D Spearman -0.0138, strong minus weak/panic -0.17 pct
  - 20D Spearman -0.0030, strong minus weak/panic -0.19 pct
  - 60D Spearman -0.0875, strong minus weak/panic -0.84 pct
- Simple regime timing did not beat fixed DCA in a production-worthy way.
- `panic` can contain rebound windows; do not interpret regimes linearly as strong=buy and panic=sell.

## GP Research Result

- Research script: `scripts\research_a_share_market_state_gp_dca.py`.
- Report: `results\research\a_share_market_state_gp_report.md`.
- Initial loose research found a rule, but it failed acceptance:
  - `style_score >= 1.1998z` then half allocation, otherwise normal allocation
  - raw `style_score` threshold about 77.02
  - nodes=1, depth=1
- 2025-2026 sample-out result:
  - baseline total return 61.91%, max drawdown -21.86%, Calmar 1.266
  - GP total return 55.54%, max drawdown -20.00%, Calmar 1.259, invested ratio 85.71%
- The loose GP result failed acceptance:
  - total return below baseline
  - Calmar not improved
  - key themes did not pass stability checks
  - invested return improvement is mainly cash-cushion / lower-investment effect
- After tightening the research objective and acceptance gates, no GP rule survived constraints:
  - final acceptance reason: `no_gp_rule`
  - invested ratio is now a hard constraint at >= 95%
  - total return below baseline is a hard rejection
  - validation rule selection includes key-theme stability
  - no-op / baseline-identical rules do not count as theme-stable
- Tightened validation command completed with: `No GP rule survived constraints`.
- Conclusion: GP did not prove the signal is more than noise fitting. Do not enter shadow mode.

## GP / GA Research Guardrails

- Current GP implementation does not show an obvious same-day leakage bug: train standardization, train thresholds, and next-trade signal shift are present.
- The previous loose objective was distorted: fitness over-rewarded invested return, invested-ratio penalties were too soft, acceptance allowed 85% invested ratio, and validation did not enforce theme stability.
- The research-only script was tightened:
  - invested ratio >= 95% is a hard constraint
  - total return below baseline is rejected
  - fitness prioritizes total return and Calmar; invested return is only weak auxiliary evidence
  - key-theme stability is checked in validation, especially新能源、科技成长、宽基/指数主题
  - cash-cushion attribution separates total-return alpha, invested-return alpha, Calmar alpha, drawdown alpha, and invested-ratio gap
- GA is not allowed to continue from the current state because there are no valid GP candidates.
- GA may be used only as research-only validation weighting after fixed, non-no-op GP candidates already satisfy the tightened gates.
- Test data must remain fully locked; do not tune on 2025-2026.

## GP And Random-Forest Factor Selection Decision

- GP remains a research-only candidate-factor discovery mechanism. It may
  propose nonlinear expressions, but a GP expression is not a strategy, an
  approved factor, or evidence of investable alpha by itself.
- The current GP paths are separate:
  - `scripts\gp_factor_evolve.py` writes walk-forward expression candidates to
    `data\factor\ic\gp_evolve_*.json` for research and UI display.
  - The `/api/gp_register` path can compute, cache, and register a specifically
    selected expression through `data\factor\gp\gp_factors.json`, but that file
    was absent during the 2026-07-11 read-only inspection; current evolved
    expressions were therefore not active registered GP factors.
  - `composite_evolved_mom_quality = abs(mom_1m) * gain_loss_ratio` is a prior
    GP discovery manually frozen as an ordinary composite research factor.
  - A-share market-state GP is a separate DCA multiplier study and remains
    failed with `no_gp_rule`.
- Historical GP artifacts must not be promoted on headline IC alone. In
  particular, very high reported OOS IC requires a timing, label, fill,
  duplicate-sample, and NAV-basis audit before it can be interpreted as signal.
- Random forest is approved only as a future research challenger for factor
  selection after the data and backtest gates permit factor research. It must
  not replace the current rule score, write `execution_score`, affect
  `buy_amount`, enter shadow mode, or become a production recommendation.
- Intended random-forest role: screen base factors and GP candidates for
  incremental nonlinear information after data-quality, economic-identity,
  IC/IR, significance, stability, and correlation filtering.
- Do not select factors from impurity/Gini importance alone. Required research
  design is time-ordered walk-forward training, test-only permutation
  importance, grouped permutation for correlated factors, multiple seeds and
  windows, and locked holdout data. Random train/test splitting is prohibited.
- The future comparison must use the same frozen universe, labels, timing,
  costs, and execution assumptions for three challengers: current rule score,
  IC/IR selection, and IC/IR-prefiltered random-forest selection. Evaluate OOS
  IC/IR and importance stability first; only after credible return data exists
  may cost-adjusted return, drawdown, turnover, exposure, and benchmark-relative
  performance be cited.
- Candidate retention should prefer the intersection of stable IC/IR, stable
  grouped OOS permutation importance, independent economic meaning, and low
  redundancy. Random-forest importance is supporting evidence, not automatic
  factor admission.
- Current authorization remains unchanged: `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`. No random-forest implementation or experiment is
  authorized while the backtest credibility and eligibility gates are blocked.

### TODO - GP And Random-Forest Route

1. Complete: synthetic contract mechanics.
2. Complete: minimum real-source contract design and four independent reviews.
3. Complete: formal contract status closeout
   (`REAL_SOURCE_CONTRACT_APPROVED` via
   `ff24762ee35f81c4702eba4d2a27ca5021066c5b`).
4. Next: design and freeze the assembly scope for a real-source evidence packet;
   do not execute a probe.
5. Then: submit the real evidence packet.
6. Then: independent packet admission review.
7. Only after packet `PASS` may bounded probe eligibility be discussed.
8. Probe execution still requires a separate, bounded, explicit authorization.
9. After adjusted NAV and backtest Gate clearance, GP/RF factor research may be
   considered.
10. RF remains only a research challenger after IC/IR prefilter and does not
    enter `buy_amount`.
11. Before any factor experiment, obtain an approved return basis and explicit
    Gate re-evaluation that permits factor mining and optimization research.
12. Perform a read-only design audit of factor timestamps, labels, cross-fund
    forward-fill behavior, duplicate samples, frozen universe membership, and
    QDII publication/visibility timing. Treat the current high GP OOS IC as
    untrusted until this audit closes.
13. Freeze a research protocol: universe, factor dictionary, train/test windows,
    purge/embargo rule, forward-return label, costs, seeds, correlation groups,
    baselines, metrics, and rejection thresholds. Keep the final holdout locked.
14. Only after explicit authorization, build a research-only random-forest
    challenger using training-window IC/IR preselection and test-window grouped
    permutation importance. Do not connect it to production scoring.
15. Compare current rules, IC/IR, and RF-assisted selection on identical
    walk-forward folds. Reject RF if importance is unstable, incremental OOS
    signal is absent, or any apparent gain disappears after costs and exposure
    matching.
16. Independently review any surviving factor set. A later shadow proposal
    requires a separate decision; production wiring always requires explicit
    approval.

### Explicit non-TODO / forbidden now

- No random-forest training, feature selection, parameter search, or report.
- No new GP evolution, GP registration, GA continuation, or factor promotion.
- No use of current GP result files as production evidence.
- No change to `core\scoring.py`, `daily_strategy`, `execution_score`,
  `score_to_amount`, or `buy_amount` from GP or random-forest results.
- No factor mining, optimization, shadow mode, production wiring, or Gate
  bypass while the current allowed flags remain false.
- No API call, endpoint probe, fetch, scrape, real sample generation,
  transform, checker, pipeline, or backtest for the real-source route.
- No `data/**` or `results/**` writes for that route.

## Do Not Do Without Explicit User Approval

- Do not connect A-share state or GP/GA results to production buy amounts.
- Do not modify `daily_strategy` allocation logic for 012922 or 021842 based on A-share state.
- Do not call A-share state `strong` a buy signal.
- Do not run full data backfills or slow network-heavy jobs by default.
- Do not clean or delete CSV outputs as part of unrelated research.
- Do not commit research outputs or code unless the user explicitly asks for a commit and the staged range is reviewed.
- Pilot NAV manifest/checksum 已建立，仅覆盖 tracked 的 012922/017641/021842 三个 pilot CSV，仍不代表全量 NAV 入库。

## Portfolio Baseline Checker Closure

- `scripts/check_portfolio_baseline.py --check` adds a read-only portfolio baseline checker over `tests/fixtures/portfolio_validation` only; it is a local regression guard, not a data backfill, network job, shadow-mode hook, or production trading path.
- The fixture is an immediate-confirm research baseline with `return_basis=unit_nav_unadjusted_research_only`, `production_allowed=false`, and `execution_timing=current_immediate_confirm_research_baseline`.
- The checker validates fixture math for cash, position value from `positions * nav`, fees, portfolio value, daily return, open-position count, and trade count. Passing this fixture does not prove production returns or adjusted/accumulated NAV correctness.
- This closure does not change `buy_amount`, shadow mode, production trading, `daily_strategy`, or any core trading logic.
- The earlier read-only settlement-lag test-surface design has now advanced to the Settlement Lag Foundation below.

## Settlement Lag Foundation

- The prior Immediate Next TODO for test-first T trading confirmation / settlement lag is complete in the current local closure.
- Implementation scope stayed narrow: `tests/test_t_trading_e2e.py`, `core/trading/position.py`, `core/trading/executor.py`, `core/trading/engine.py`, `docs/daily_signal_math_contract.md`, and `docs/project_memory.md`.
- `subscribe_confirm_lag_days` controls calendar-day subscription confirmation lag. Before confirmation, bought shares stay in pending subscriptions and do not enter `positions` or FIFO `lots`.
- `redeem_settlement_lag_days` controls calendar-day redemption cash settlement lag. Before settlement, redeemed cash stays as pending redemption receivable and does not enter available `cash`.
- `total_value` includes available cash, confirmed position market value, and pending redemption receivable. Available cash excludes pending redemption receivable, and position market value uses confirmed shares only.
- Short-redemption holding period starts from the subscribe confirmation date.
- Diagnostics record `settlement_lag_basis: "calendar_days"` with the active lag assumptions.
- This is research/backtest-only execution plumbing. It does not affect `buy_amount`, `daily_strategy`, shadow mode, production trading, factor mining, parameter optimization, NAV manifest, portfolio baseline fixture, `data/**`, `results/**`, `api/**`, `strategies/**`, or scripts.
- Validation for this closure: `py_compile` passed; `tests/test_t_trading_e2e.py` passed with 30 tests; `tests/test_research_dca_t_bridge.py tests/test_daily_strategy_math.py` passed with 24 tests; `scripts/run_tests.py --check-nav-manifest` passed; `scripts/check_portfolio_baseline.py --check` passed.
- Remaining limitation: settlement lag is still `calendar_days`, not a real trading-day calendar, business-day calendar, holiday-roll convention, or QDII fund-company settlement-rule calendar.
- Next priority should not be factor mining, parameter optimization, shadow mode, or production trading. If work continues, first design either real business-day/fund-rule settlement calendars or portfolio-level validation.

## Settlement Lag Calendar Resolver MVP

- Current local closure extends the Settlement Lag Foundation with a pluggable settlement-date resolver for T-trading research/backtests.
- Scope stayed narrow: `tests/test_t_trading_e2e.py`, `core/trading/settlement_calendar.py`, `core/trading/engine.py`, `docs/daily_signal_math_contract.md`, and `docs/project_memory.md`.
- `settlement_lag_basis` now supports `calendar_days` and `business_days`; omitting it keeps the default `calendar_days` behavior.
- `calendar_days` preserves the prior natural-day lag semantics, including confirmation / settlement dates that can fall on non-NAV days and only appear in portfolio state on the next NAV loop date.
- `business_days` is a fixture-only research/backtest resolver. It starts counting after the execution date, skips weekends, and skips dates passed through `settlement_holidays`.
- This MVP does not implement real China/overseas trading calendars, QDII fund-company rules, fund announcements, channel-specific settlement, quota limits, shadow mode, production trading, factor mining, or parameter optimization.
- Portfolio accounting semantics are unchanged: pending redemption receivable enters `total_value` but not available `cash`; confirmed shares only enter positions/lots after confirmation; lot `buy_date` remains the confirmation date; short-redemption holding period still starts from lot `buy_date`.
- Diagnostics now record the lag basis, roll rule, business-day calendar enabled flag, and settlement holiday fixture count/status.
- Next priority remains either portfolio-level validation or real fund-rule / business-day calendar design. Do not route this work into factor mining, parameter optimization, shadow mode, or production wiring.

## QDII Fixture Rule Calendar And NAV-Basis Contract MVP

- Current local closure extends the T-trading settlement resolver with `fund_rule_calendar`, an optional fixture-level QDII/fund rule input for research/backtests only.
- Rule rows may match `fund_code`, `side`, `trade_date`, `lag_days`, `lag_basis`, `settlement_holidays`, and `roll_rule`, and may return subscribe `confirm_date` / `confirmation_date` or redeem `settlement_date`. Missing rules fall back to the existing `calendar_days` / `business_days` behavior.
- `lag_days <= 0` still resolves immediately to `trade_date`, even when QDII fixture rules are present.
- Engine diagnostics now mark `fund_rule_calendar_enabled` and `qdii_fixture_rule_enabled`; Portfolio pending semantics are unchanged.
- QDII fixture tests lock the research accounting boundary: pending subscriptions do not enter positions/value before confirmation, pending redemption receivable enters `total_value` but not available `cash`, and short-redemption lot `buy_date` remains the confirmation date.
- NAV integrity remains separate from settlement rules: execution price uses unit NAV, return metrics may prefer adjusted/acc NAV when actually present, and unit-only QDII fixtures must not be relabeled as adjusted or production-grade.
- This is not a production QDII calendar. It does not implement real fund-company announcements, sales-channel settlement rules, China+overseas combined holidays, quota limits, NAV publication SLAs, factor mining, parameter optimization, shadow mode, or production trading.

## QDII Fund Rule Calendar Proof Contract Next Step

- This docs-only closure defines the read-only proof contract for the `fund_rule_calendar_not_production` blocker. It does not implement a real calendar, fetch announcements, write data/results, change strategy logic, or change gate status.
- Current fixture-level `fund_rule_calendar` can only prove accounting behavior when explicit rules are supplied: delayed subscribe confirmation, delayed redeem settlement, pending subscription exclusion from positions/value, pending redemption receivable inclusion in `total_value`, and short-redemption holding period from confirmed lot `buy_date`. It cannot prove real QDII executable timing or availability.
- A future real calendar/rule source must provide source identity and provenance before it can enter the proof chain: provider/source identity, `fund_code`, sales channel, rule effective dates, subscribe confirmation rule, redeem settlement rule, China holiday calendar, overseas market holiday calendar, combined holiday roll convention, NAV `valuation_date`, NAV `publication_date`, NAV `visible_date`, quota semantics, purchase suspension semantics, redeem suspension semantics, retrieval method, source version, manifest/checksum/config/command/commit.
- Required timing separation: `trade_date`, confirmation date, settlement date, NAV valuation date, NAV publication date, and NAV visible date must be distinct fields or explicitly mapped by source rules. A NAV date alone is not proof that the value was visible to the strategy or executable for a trade.
- Required channel separation: fund-company rules and sales-channel rules must not be mixed unless the source contract states the applicable channel, effective dates, and conflict-resolution rule. A generic fund rule cannot be assumed to apply to every broker/platform/sales channel.
- Mandatory rejection rules: weekend-only `business_days` is not a real QDII calendar; fixture `fund_rule_calendar` rows are not production trading rules; hand-written holiday tables without source provenance are not accepted; NAV date must not be treated as visible date; fund-company and sales-channel rules must not be merged silently; this contract must not be used to start backtests for conclusions, optimization, shadow observation, or production.
- Allowed next step is limited to read-only calendar-rule candidate evaluation design, fixture tests for rejection semantics, and a source provenance checklist. That future work must still avoid fetch/backfill, `data/**`, `results/**`, allowlist/manifest changes, factor mining, optimization, shadow mode, and production wiring unless explicitly assigned in a later scope.
- Promotion condition remains future-only: `fund_rule_calendar_not_production` can only be reconsidered after real source provenance, effective dates, channel rules, China and overseas holidays, combined roll convention, NAV lag/visibility, quota and suspension semantics, manifest/checksum/config/command/commit evidence, and checker evidence are all closed, followed by explicit gate re-evaluation. This round does not move the blocker out.
- The gate remains `BACKTEST_CREDIBILITY_BLOCKED`; eligibility remains `BACKTEST_ELIGIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Portfolio Validation MVP

- Current local closure extends `scripts/check_portfolio_baseline.py --check` from one immediate-confirm fixture into a deterministic portfolio accounting fixture suite.
- Scope stayed narrow: `scripts/check_portfolio_baseline.py`, `tests/test_portfolio_baseline_validation.py`, `tests/fixtures/portfolio_validation/**`, `docs/daily_signal_math_contract.md`, and `docs/project_memory.md`.
- The checker discovers the legacy root fixture plus direct scenario subdirectories. A scenario subdirectory without `manifest.json` fails clearly instead of being silently ignored.
- New scenario fixtures cover immediate confirmation, calendar-day confirmation/settlement lag, business-day fixture dates, short-redemption fee attribution, and NAV basis marker protection.
- The accounting baseline validates `cash`, `confirmed_position_value`, `pending_subscription_amount`, `pending_redemption_receivable`, `total_value`, fee attribution, `daily_return`, `n_positions`, `n_trades`, and `nav_basis_used`.
- `pending_subscription_amount` remains outside `total_value`; `pending_redemption_receivable` enters `total_value` but not available `cash`; confirmed shares only enter position value after `confirm_date`.
- `production_allowed` must be `false`; `return_basis` and `nav_basis_used` must stay marked `unit_nav_unadjusted_research_only` for the current fixture set.
- This is an expected-ledger portfolio accounting baseline, not a full T-trading engine replay, not real QDII settlement validation, not adjusted/accumulated NAV completeness, and not production return evidence.
- This closure does not affect `buy_amount`, `daily_strategy`, shadow mode, production trading, `api/**`, `strategies/**`, `data/**`, `results/**`, or core trading engine paths.
- The next priority still must not be factor mining, parameter optimization, shadow mode, or production wiring. Real QDII calendars, full fund-rule settlement, full adjusted/acc NAV coverage, and production-grade portfolio validation remain incomplete.

## Portfolio Validation Proof Contract Next Step

- This docs-only closure defines the read-only proof contract for the `portfolio_fixture_only_validation` blocker. It does not run a real portfolio backtest, generate `results/**`, change trading logic, or change gate status.
- Current portfolio validation proves deterministic fixture accounting invariants only: `cash`, confirmed position value, pending subscription amount, pending redemption receivable, total value, fee attribution, `daily_return`, `n_positions`, `n_trades`, and `nav_basis_used`.
- Current fixture success cannot prove production-grade portfolio returns because the fixtures still use `unit_nav_unadjusted_research_only`, lack qualified NAV basis per fund, real fund-rule/QDII calendars, real fee-table and trading-constraint coverage, real input manifests, full T-engine replay, benchmark definition, and cash-flow/performance attribution.
- Future production-grade portfolio validation must provide qualified NAV basis per fund; separated `signal_date`, `visible_date`, `execution_date`, confirmation date, and settlement date; real fund fee table and fee attribution; purchase/redeem suspension and quota rules; real fund-rule calendar / QDII calendar evidence; input position/trade/cash-flow manifest; expected ledger with cash, position value, pending subscription, pending redemption receivable, fees, total value, exposure, and turnover; benchmark and baseline definition; reproducible command/config/commit/checksum; and no `data/**` or `results/**` writes unless a later task explicitly approves them.
- Mandatory rejection rules: fixture pass is not real backtest pass; `unit_nav_unadjusted_research_only` is not a production return basis; fixture `daily_return` is not strategy alpha; ad hoc results without manifest/checksum/config/commit are not validation evidence; portfolio fixture success must not unlock factor mining, optimization, shadow observation, production, `buy_amount`, or `daily_strategy`.
- Allowed next step is limited to read-only production validation design, fixture rejection-semantics tests, manifest schema design, and an expected-ledger coverage checklist. These future steps must remain fixture/checker scoped unless a later task explicitly authorizes real data or result artifacts.
- Promotion condition remains future-only: `portfolio_fixture_only_validation` can only be reconsidered after qualified NAV, real calendars/rules, fees/constraints, input and output manifests, complete ledger coverage, benchmark/cash-flow attribution, and checker evidence all close, followed by explicit gate re-evaluation. This round does not move the blocker out.
- The gate remains `BACKTEST_CREDIBILITY_BLOCKED`; eligibility remains `BACKTEST_ELIGIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Portfolio Fee Attribution Invariant Quick Fix

- Current workspace has an in-progress, uncommitted quick fix after `71a70d7 Add deterministic portfolio accounting baseline fixtures`.
- The quick fix target is narrow: enforce the portfolio baseline invariant `fees == subscribe_fee + redeem_fee + short_redemption_fee` for new scenario fixtures.
- Reported local implementation files are `scripts/check_portfolio_baseline.py` and `tests/test_portfolio_baseline_validation.py`; this memory update adds `docs/project_memory.md` to the pending target diff.
- Reported implementation behavior: `_compare_expected` calls a fee-attribution check after parsing expected daily amounts and before field-by-field computed comparisons.
- New scenario fixtures should fail if expected `fees` differs from the fee-attribution sum. The error message should include fixture/scenario, date, `fees`, `subscribe_fee`, `redeem_fee`, `short_redemption_fee`, and `attribution_sum`.
- New scenario trades with `fee > 0` and empty `fee_type` should fail; the legacy root fixture remains backward compatible.
- Reported tests added locally: `test_expected_fee_attribution_sum_mismatch_fails_clearly` and `test_new_scenario_positive_fee_requires_fee_type`.
- Reported validation before this memory update: `python -m py_compile scripts\check_portfolio_baseline.py` passed; `python -m pytest tests\test_portfolio_baseline_validation.py` passed with 17 tests; `python scripts\check_portfolio_baseline.py --check` passed with 6 fixtures and 23 days; `git diff --check` passed with only existing line-ending warnings.
- This quick fix has not been re-reviewed after the second implementation attempt, has not been staged, has not been committed, and has not been pushed.
- The next window should start with review, not implementation. Review only these target files: `scripts/check_portfolio_baseline.py`, `tests/test_portfolio_baseline_validation.py`, and `docs/project_memory.md`.
- If review passes, submit only those target files with explicit paths. Do not use `git add -A`; do not stage unrelated dirty/untracked files. Suggested commit message: `Enforce portfolio fee attribution invariant`.
- The workspace still contains many unrelated dirty/untracked files under areas such as `core/**`, `scripts/**`, `tools/**`, `api/**`, `data/**`, and `results/**`; they must remain untouched unless explicitly assigned.
- This quick fix is still research/backtest-only. It does not affect `buy_amount`, `daily_strategy`, shadow mode, production trading, core trading engine paths, factor mining, parameter optimization, `data/**`, or `results/**`.

## Backtest Result Artifact Manifest Schema Closure

- Added `docs\backtest_result_artifact_manifest_schema.md` as a fixture-level contract sample for `scripts\check_backtest_result_artifact.py`.
- This is docs-only. It does not change checker logic, tests, trading logic, `buy_amount`, `daily_strategy`, API paths, production trading, or any gate logic.
- No golden JSON fixture was added; the schema document uses an inline placeholder sample only and does not create a manifest under `data/**`, `results/**`, allowlists, or pilot NAV CSV paths.
- The documented complete shape can only return `BACKTEST_RESULT_ARTIFACT_CONTRACT_ONLY`; it does not prove real data, real backtest execution, credible returns, human review closure, or production-grade credibility.
- The document enumerates the required field groups accepted by the checker: strategy, command, config, code, universe, data_sources, raw_inputs, fund_nav_basis, return_basis, timing, calendar, assumptions, ledger, trades_orders, benchmark, metrics, logs, gate_snapshot, and permission_flags.
- Rejection examples now explicitly cover summary-metrics-only artifacts, missing ledger/checksum evidence, unknown NAV basis, missing timing dates, non-blocked gate snapshots, any true permission flag, and research-only/degraded bases claiming production.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- This closure does not run a real backtest, fetch/backfill/pipeline/market/LLM/news/factor-mining/optimization/shadow/production job, or write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files.
- The next smallest gap remains human review closure and, later, a true evidence package for qualified NAV source, real calendars/rules, fee/constraint coverage, ledger/checksum artifacts, and explicit gate re-evaluation. This schema/sample alone does not promote anything.

## Backtest Result Artifact Manifest Schema Sample Test

- Added a focused test that reads the first `json` fenced block from `docs\backtest_result_artifact_manifest_schema.md`, parses it with `json.loads`, and passes it directly to `build_result_artifact_summary_from_manifest`.
- The test asserts the inline sample remains `BACKTEST_RESULT_ARTIFACT_CONTRACT_ONLY`, has `production_grade_credible=false`, unlocks no permission flags, preserves blocked eligibility/credibility gate snapshots, and reports no checker blockers.
- This is test/memory only. It does not change checker logic, schema text, trading logic, `buy_amount`, `daily_strategy`, API paths, production trading, or gate logic.
- It does not run a real backtest, fetch/backfill/pipeline/market/LLM/news/factor-mining/optimization/shadow/production job, or write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files.
- The current gate state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- The next smallest gap remains human review closure and, later, a true evidence package for qualified NAV source, real calendars/rules, fee/constraint coverage, ledger/checksum artifacts, and explicit gate re-evaluation.

## Backtest Checker Human Review Packet Prepared

- Added `docs\backtest_checker_human_review_packet.md` as a pending human review packet/checklist for the Gate Checker / Artifact Checker trust base.
- This is docs-only. It does not change checker logic, tests, strategy logic, `buy_amount`, `daily_strategy`, API paths, production trading, or any gate logic.
- The packet explicitly keeps `review_status: pending` and requires a human reviewer to fill `reviewer`, `review_date`, `commit_or_worktree_scope`, `reviewed_files`, `commands_reviewed`, checklist results, `findings`, `decision`, and `explicit_non_promotion_statement`.
- The packet lists the narrow files and commands to be reviewed, including the checker scripts, focused tests, NAV/source/artifact contracts, and project memory. These are review inputs only; this closure does not execute the checker, pytest, real backtest, fetch/backfill/pipeline/market/LLM/news/factor-mining/optimization/shadow/production flows.
- The checklist covers read-only behavior, no output path / mkdir / writes, no fetch/backfill/network/LLM, no strategy execution, deterministic same-input output, NAV basis contract alignment, missing NAV no silent exclusion, unit-only non-promotion, `acc_nav` not impersonating `adjusted_nav`, artifact manifest shape-only validation, schema sample consistency, explainable blocked output, all false permission flags, and no `data/**` / `results/**` / allowlist / manifest / pilot NAV mutation.
- This is not a completed human review and must not be described as human review closure. It does not sign off the trust base, does not prove any real backtest result credible, and does not unlock factor mining, optimization, shadow mode, production, `buy_amount`, `daily_strategy`, API paths, production trading, or any permission flag.
- Even a future `review_status: complete` record can only support the checker trust base. It does not prove real backtest numbers trustworthy and does not bypass the need for qualified NAV source identity, real calendars/rules, fee/constraint evidence, ledger/checksum artifacts, and explicit later gate re-evaluation.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- This closure did not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files, and did not stage or commit anything.
- The next smallest gap is an actual human review record filled by a human reviewer against this packet. Until that happens, `review_status` remains pending and no gate can be unlocked.

## Stepwise Trust-Base And Strategy Intake Plan

- This docs-only memory update records the next working mode: proceed step by step, with explicit stop conditions, instead of continuing to add recursive checkers or doing strategy intake, data work, real backtests, optimization, and promotion in one batch.
- The current human review packet remains `review_status: pending`. The user does not need to claim expert human signoff. A future review may be downgraded to a factual checklist with `pass` / `fail` / `unknown` items, but any `unknown` or blank required item keeps the review incomplete and cannot unlock gates.
- The finite trust base remains: contract documents, small read-only checkers, focused fixtures/tests, factual human review, and only then a future explicit gate re-evaluation. Do not add a checker-of-checker chain unless a concrete missing deterministic fact cannot be covered by existing contracts, tests, or factual review.
- Open-source strategies may be evaluated later, but only through a separate strategy-intake step. Intake may document license, asset universe, frequency, data assumptions, signal timing, execution price, fees, slippage, cash handling, look-ahead risks, parameter risks, and whether the idea can be reduced to a toy or baseline fixture.
- Open-source strategies must not be copied directly into the current pipeline, used to bypass NAV/source/calendar/ledger blockers, used as production evidence, or used to unlock factor mining, optimization, shadow mode, production, `buy_amount`, `daily_strategy`, API paths, production trading, or any permission flag.
- The preferred sequence is now: first preserve the current docs-only pending-review state; next, if needed, create a factual human-review checklist record; later, perform one narrow open-source strategy intake; after that, test only a minimal baseline or toy fixture before any real data or result artifact work is considered.
- This update does not run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows. It does not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Workspace Noise Read-Only Inventory

- After checkpoint `85b37f614261adbf7e847081ab103510f8a2be77 Document stepwise trust-base plan`, the target docs checkpoint is clean: `docs/project_memory.md` and `docs/backtest_checker_human_review_packet.md` both report no pending changes in a path-limited status check.
- A read-only workspace inventory reported `staged=0`, `modified=41`, `deleted=0`, and `untracked=30889`. This inventory is only for token/noise planning and is not a cleanup approval.
- Top-level dirty/untracked distribution reported: `core=18`, `scripts=60`, `tools=10`, `tests=10`, `api=5`, `data=30629`, `results=129`, `logs=55`, `docs=2`, `root=11`, and `other=1`.
- The largest token/noise source is untracked `data/**`, especially `data/factor/**`, followed by `results/**`, `logs/**`, root pytest/log/temp files, and broad source changes under `core/**`, `scripts/**`, `tools/**`, `tests/**`, and `api/**`.
- Read-only suggested categories were: likely generated/cache/logs `850`; likely data artifacts `29948`; likely result artifacts `23`; likely source changes `105`; must-preserve or uncertain `4`; possible `.gitignore` candidates `1437`.
- This inventory did not clean, delete, move, stage, commit, reset, checkout, or write files. It did not run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- Next token-saving step should be conservative: either continue path-limited commands only, or prepare a separate `.gitignore` proposal from this inventory without deleting files. Do not remove generated/data/result artifacts unless a later task explicitly names the paths and preservation decision.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Gitignore Proposal Read-Only Inventory

- After checkpoint `6492684 Document workspace noise inventory`, a read-only `.gitignore` review confirmed that `.gitignore` already exists. It currently covers some `data/*` paths, `_libs/`, Python cache/build artifacts, IDE/OS files, and local Claude/Codegraph/Cursor/Gemini/MCP configuration. `.git/info/exclude` contains only Git default comments and no active local exclude rules.
- Existing ignore behavior already covers `__pycache__/` and `*.pyc`. It does not currently ignore `_temp_*.txt`, `.pytest*.log`, `logs/`, `data/factor/cache/`, `data/factor/daily/`, `results/`, `reports/`, `api/test_e2e.html`, or `api/test_result.png`.
- Minimal low-risk ignore candidates are `.pytest*.log` and `_temp_*.txt`. `.pytest_cache/` is also safe but may already be effectively covered by existing Python/test cache rules.
- Generated-artifact candidates are `results/**`, `reports/**`, `api/test_e2e.html`, and `api/test_result.png`. These would reduce future status noise, but `results/**` and `reports/**` may hide new outputs that a later workflow might intentionally want to version, so they require an explicit decision before editing `.gitignore`.
- `logs/**` is not recommended for the smallest patch by default because many `logs/*.md` entries appear to be work records and may be intentionally versioned. Treat it as a later explicit policy decision, not a cleanup shortcut.
- `data/**`, `data/factor/**`, `data/factor/cache/`, and `data/factor/daily/` are not recommended yet. They are the biggest noise source, but they may contain research inputs, reproducibility data, or generated data whose governance has not been decided.
- This review did not edit `.gitignore`, write files, clean, delete, move, stage, commit, reset, checkout, or run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- Next possible token-saving action is a narrow `.gitignore` patch containing only `.pytest*.log`, `_temp_*.txt`, and optionally the two `api/test_*` generated artifacts. Defer `data/**`, `data/factor/**`, `results/**`, `reports/**`, and `logs/**` unless the user explicitly accepts the versioning tradeoff.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Minimal Gitignore Noise Patch

- `f5d5ceb7a06da77b89521c302a1c3c318c9dc60d Ignore local runtime test artifacts` is complete. It changes only `.gitignore`.
- The patch added low-risk local noise rules: `.pytest*.log`, `_temp_*.txt`, `api/test_e2e.html`, and `api/test_result.png`.
- The patch deliberately did not add `data/**`, `data/factor/**`, `results/**`, `reports/**`, or `logs/**` ignore rules. Those paths remain explicit future policy decisions because they may contain research inputs, reproducibility data, generated artifacts, reports, or work records that should not be hidden casually.
- Reported verification: `git diff --check -- .gitignore` passed with only the known LF/CRLF line-ending notice and no whitespace error; `git diff-tree` / commit scope showed only `.gitignore`; post-commit path-limited status for `.gitignore` and `docs/project_memory.md` was clean.
- This `.gitignore` change did not clean, delete, move, stage unrelated paths, reset, checkout, or run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- This memory entry is docs-only. It does not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files, and it does not change gate status or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Backtest Checker Factual Checklist Mode

- This docs-only update extends `docs\backtest_checker_human_review_packet.md` with Factual Checklist Mode for non-expert users to mark observable fact items only.
- Each factual item result is limited to `pass`, `fail`, or `unknown`; any `unknown`, blank item, or `fail` keeps the review incomplete.
- `review_status` remains `pending`. This update does not complete signoff, does not claim review completion, and does not unlock any gate.
- Factual Checklist Mode cannot prove real backtest results credible and cannot replace qualified NAV source identity, real calendar/rule evidence, fee and constraint coverage, ledger/checksum artifacts, or later explicit gate re-evaluation.
- This update did not run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- This update did not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files, and did not modify `.gitignore`.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Minimal Gitignore Effect Measurement

- After checkpoint `c65cf46 Document minimal gitignore noise patch`, a read-only status measurement confirmed `.gitignore` and `docs/project_memory.md` were clean.
- The visible untracked count decreased from `30889` to `30879`, so the minimal `.gitignore` patch reduced visible untracked noise by `10`.
- The ten specified local noise files disappeared from visible untracked status: `.pytest_daily_fetch.log`, `.pytest_review.log`, `.pytest_review_s.log`, `.pytest_tests_only.log`, `.pytest_ttrading.log`, `_temp_it_cells.txt`, `_temp_it_vals.txt`, `_temp_top_cells.txt`, `api/test_e2e.html`, and `api/test_result.png`.
- Post-patch top-level distribution still shows the main noise source unchanged: `data=30629`, `results=129`, `logs=55`, `core=18`, `scripts=60`, `tools=10`, `tests=10`, `api=3`, `docs=2`, `root=3`, and `other=1`.
- The practical conclusion is that the low-risk ignore patch worked as intended but only removed local runtime/test clutter. Meaningful token reduction now requires either continuing path-limited workflows or making explicit governance decisions for `data/**`, `results/**`, `reports/**`, and `logs/**`.
- This measurement was read-only. It did not write files, clean, delete, move, stage, commit, reset, checkout, or run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- This memory entry is docs-only. It does not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files, and it does not change gate status or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Data Result Log Governance Read-Only Inventory

- After checkpoint `cb28d60 Document minimal gitignore effect`, a read-only governance inventory confirmed `.gitignore` and `docs/project_memory.md` were clean before the inventory.
- Directory overview: `data/` has `tracked=3`, `modified_tracked=0`, `untracked=30629`, about `33323` files, and about `1.33 GB`; `results/` has `tracked=2`, `modified_tracked=0`, `untracked=129`, about `131` files, and about `28.56 MB`; `logs/` has `tracked=39`, `modified_tracked=0`, `untracked=55`, about `94` files, and about `199.93 KB`; `reports/` has `tracked=0`, `modified_tracked=0`, `untracked=1`, about `1` file, and about `1.66 KB`.
- Important tracked anchors remain: `data/historical/nav/012922.csv`, `data/historical/nav/017641.csv`, `data/historical/nav/021842.csv`, `results/signal_factor_coverage.csv`, `results/signal_factor_coverage.json`, and multiple tracked `logs/*.md` work records. These are not cleanup candidates.
- Largest `data/` buckets reported: `data/news/fundamental` with `1433` files and about `294.04 MB`; `data/raw/signal` with `6806` files and about `253.98 MB`; `data/raw/market` with `1781` files and about `183.43 MB`; `data/historical` with `14` files and about `124.42 MB`; `data/market/stock` with `683` files and about `122.74 MB`; `data/factor/cache` with `784` files and about `85.02 MB`; `data/historical/nav` with `1980` files and about `84.47 MB`; `data/factor/daily` with `15858` files and about `74.89 MB`; `data/raw/fund` with `1984` files and about `52.99 MB`; `data/factor/tsfresh` with `6` files and about `50.67 MB`.
- Governance classification: `data/historical/nav/*.csv` tracked pilot NAV files, `results/signal_factor_coverage.csv/json`, tracked `logs/*.md`, and `data/historical/**` source-like data should not be ignored or cleaned now. `data/factor/cache/` is the clearest cache candidate for a future ignore rule. `results/**`, `reports/**`, `data/factor/tsfresh/`, and parts of `data/factor/daily/` may be generated artifacts, but they require explicit policy before hiding them. `data/news/fundamental/`, `data/raw/signal/`, `data/raw/market/`, `data/raw/fund/`, and `data/market/stock/` may be reproducibility or offline data assets and must be preserved until the user decides their data-governance role.
- Practical conclusion: continue path-limited workflows by default. Any next `.gitignore` or cleanup step should be a separate explicit policy decision, probably starting with a narrow read-only review of `data/factor/cache/`; do not broadly ignore or delete `data/**`, `results/**`, `reports/**`, or `logs/**`.
- This inventory was read-only. It did not write files, clean, delete, move, stage, commit, reset, checkout, modify `.gitignore`, or run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- This memory entry is docs-only. It does not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files, and it does not change gate status or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Backtest Checker Factual Checklist Static Review Result

- A separate execution window completed a static factual checklist review against `docs\backtest_checker_human_review_packet.md`, `docs\project_memory.md`, and the related checker/test trust-base files. This was a factual checklist result only, not completed human review, not signoff, and not a gate unlock.
- Reported result for every Factual Checklist Mode item was `pass`: `target_files_reviewed`, `no_data_results_allowlist_manifest_pilot_nav_mutation`, `no_fetch_backfill_network_llm`, `no_strategy_execution`, `no_checker_pytest_without_authorization`, `all_permission_flags_false`, `acc_nav_not_described_as_adjusted_nav`, `unit_nav_not_production_return_basis`, `packet_no_completed_review_claim`, and `gate_remains_blocked`.
- `review_status` remains `pending`. The packet still requires a filled review record before any future completed-review claim; any `unknown`, blank, or `fail` item would keep the review incomplete.
- The gate remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- The execution window reported no checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- The execution window reported no writes to `data/**`, `results/**`, allowlists, manifests, pilot NAV CSV files, or `.gitignore`.
- The execution window reported `git diff --check -- docs\backtest_checker_human_review_packet.md docs\project_memory.md` passed with only Git LF/CRLF notices and no whitespace errors, and `rg` checks hit the required boundary strings.
- The execution window reported the two docs target files were path-limited clean at review time, while unrelated pre-existing workspace noise remained around `tests\test_backtest_credibility.py`, `tests\test_check_backtest_eligibility.py`, `scripts\check_backtest_result_artifact.py`, and `tests\test_backtest_result_artifact.py`; those files were not modified by that review.
- This memory update records the factual checklist result only. It does not promote any backtest result, prove return credibility, approve adjusted NAV source identity, approve calendars/rules/fees/constraints, unlock strategy intake, or authorize data/result artifact writes.

## Adjusted NAV Source Evidence Gap Read-Only Review

- A separate execution window completed a read-only static review of the adjusted NAV source contract and gate-unlock evidence gaps across the requested docs, checker scripts, and tests.
- Current reviewed evidence says there is no approved adjusted NAV source: the source contract records no trusted adjusted NAV source, project memory records `adjusted_nav_complete_count=0` and `adjusted_nav_complete_codes=[]`, and the checkers keep `missing_adjusted_nav_source` active.
- `acc_nav` remains research-only and cannot impersonate `adjusted_nav`; unit NAV and legacy `nav` remain degraded and cannot be used as production return evidence.
- Minimal future unlock evidence requires a real adjusted NAV source identity bundle, field semantics proof, QDII timing semantics, frozen-universe complete positive coverage, data-quality checks, row-level basis markers, checksums, config, command, commit, checker/test evidence, and explicit future gate re-evaluation.
- The review also confirmed that a complete artifact manifest shape alone is contract-only evidence and cannot prove real backtest credibility or unlock any gate.
- The execution window reported no file modification, creation, deletion, staging, or commit; no checker, pytest, backtest, fetch, backfill, pipeline, market/news/LLM, factor mining, optimization, shadow, or production flow; and no writes to `data/**`, `results/**`, allowlists, manifests, pilot NAV CSV files, or `.gitignore`.
- This memory update records the evidence-gap review only. It does not approve an adjusted NAV source, complete human review, promote any result, unlock strategy intake, or authorize data/result artifact writes.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Adjusted NAV Candidate Inventory Read-Only Review

- A separate execution window completed a read-only local audit for adjusted NAV source candidates. It found no source-bundle-quality adjusted NAV source that can enter `docs\adjusted_nav_source_contract.md` as an approved source.
- Local evidence contains only scaffolding or unverified ingredients: `core\metrics.py` adjusted NAV field selection, NAV basis tests, manifest timing schema fields, the AkShare unit/acc NAV adapter, AkShare dividend/split catalog entries, QDII interface probe code, and three pilot NAV files.
- The AkShare adapter currently provides unit NAV plus optional accumulated NAV. It does not provide an approved adjusted NAV series, and `acc_nav` remains research-only.
- The three pilot files `data\historical\nav\012922.csv`, `data\historical\nav\017641.csv`, and `data\historical\nav\021842.csv`, plus related allowlist/manifest records, remain `acc_nav_research_only` with `has_adjusted_nav=false` and `production_allowed=false`.
- Missing proof for every candidate still includes provider/source identity, endpoint or file contract, license or terms, source version or publication date, adjusted-field semantics, dividend/split/FX treatment, QDII publication and visible-date timing, frozen-universe coverage, checksum sample proof, and read-only contract validation.
- Rejected evidence includes `acc_nav`, unit NAV, legacy `nav`, temporary test fixtures, ETF/stock qfq/hfq prices, QDII premium or estimated NAV fields, allowlists, manifests, docs memory, and source contracts that only record status.
- The execution window reported this audit was read-only and used only `rg`, `Get-Content`, `Get-ChildItem`, and path-limited `git status`; it did not run checker, pytest, backtest, fetch, backfill, pipeline, market/news/LLM, factor mining, optimization, shadow, or production flows, and did not write `data/**`, `results/**`, allowlists, manifests, pilot NAV CSV files, or `.gitignore`.
- This memory update records the candidate inventory only. It does not approve any adjusted NAV source, transform `acc_nav` into `adjusted_nav`, promote any result, unlock strategy intake, or authorize data/result artifact writes.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## External Adjusted NAV Source Route Research

- A separate execution window completed an external adjusted NAV source route study. No candidate source was approved, no data was connected or downloaded, and no repo file was written by that review.
- Candidate routes remain evidence-collection only: vendor-direct adjusted or total-return NAV, audited reconstruction from unit NAV plus dividend/split/reinvestment rules, or explicitly limited `acc_nav` research-only use.
- The most practical route is a licensed vendor feed that directly provides an adjusted or total-return fund NAV series, but it still requires field dictionary proof, license/terms review, sample checksums, frozen-universe coverage, currency/FX semantics, and QDII `valuation_date` / `publication_datetime` / `visible_date` semantics.
- The self-built route is highest risk. It can only become reviewable if unit NAV, dividend/distribution events, split/share-class events, reinvestment convention, FX basis, QDII publication lag, holiday/stale NAV rules, formulas, and source checksums are complete and auditable.
- The `acc_nav` route remains valid only for labelled research-only work. It cannot substitute for `adjusted_nav`, cannot make a real backtest credible, and cannot unlock any backtest gate.
- Minimal future evidence packet before any `adjusted_nav_source_contract` review should include `source_contract.md`, `coverage_manifest.csv`, `sample_adjusted_nav.csv`, an `event_proof_packet/` with checksums and source references, a `validation_report.md`, and a future read-only/no-network validation command design.
- Recommended next action is outside the repo: request one offline vendor evidence packet for a small frozen-fund sample, including field dictionary, license terms, sample rows, checksums, coverage, currency basis, and QDII visible-date semantics. Do not connect an API or write local data before that evidence is reviewed.
- This memory update records source-route research only. It does not approve a source, complete human review, promote any result, unlock strategy intake, or authorize data/result artifact writes.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Adjusted NAV Gate Internal Decision

- Current engineering decision: without an approved adjusted NAV source, do not continue attempting to unlock the backtest credibility gate.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- `acc_nav` remains `acc_nav_research_only`. It cannot impersonate `adjusted_nav`, cannot clear `missing_adjusted_nav_source`, and cannot support production-grade return evidence.
- Stop condition: no further gate unlock attempt until a future evidence packet provides approved adjusted NAV source identity, field semantics, QDII timing semantics, frozen-universe complete positive coverage, checksums, reproducible read-only validation, and explicit future gate re-evaluation.
- Allowed next work is limited to either pausing gate unlock while waiting for external adjusted NAV evidence, or continuing research-only `acc_nav` / strategy intake while keeping the gate blocked.
- Forbidden work remains: source approval, gate unlock, checker/pytest/backtest/fetch/backfill/pipeline/market/news/LLM/factor mining/optimization/shadow/production flows, and writes to `data/**`, `results/**`, allowlists, manifests, pilot NAV CSV files, or `.gitignore`.

## Research-Only Strategy Intake Boundary Under Blocked Adjusted NAV Gate

- A separate execution window completed a read-only boundary review for strategy intake while the adjusted NAV gate remains blocked.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- While the adjusted NAV gate is blocked, allowed strategy work is limited to read-only research intake: source and license review, asset universe, frequency, data assumptions, signal timing, execution price, fees, slippage, cash handling, look-ahead risks, parameter risks, and whether the idea can be reduced to a toy or baseline fixture.
- `acc_nav` remains `acc_nav_research_only`; unit NAV and legacy `nav` remain degraded research or execution-price evidence. None may be treated as `adjusted_nav`.
- Forbidden work remains adjusted NAV source approval, gate unlock, real backtest, checker/pytest runs, fetch/backfill/pipeline, market/news/LLM, factor mining, optimization, shadow, production, result promotion, and writes to `data/**`, `results/**`, allowlists, manifests, pilot NAV CSV files, or `.gitignore`.
- Recommended next action is one narrow read-only open-source strategy intake memo for a single candidate strategy, ending with an explicit statement that it is not approved for backtest, optimization, shadow, or production.

## Single Strategy Intake: Research-Only DCA To T Bridge

- A separate execution window completed read-only intake for one existing local strategy idea: `Research-Only DCA To T Bridge`.
- Source basis was `docs\project_memory.md` and `scripts\research_dca_t_bridge.py` header / score transform notes.
- Strategy idea: transform already-lagged DCA `execution_score` into `research_t_score = 100 - dca_execution_score`, where low T score means buy/add and high T score means sell/reduce.
- Decision label: research-only; not approved for backtest, optimization, shadow, or production.
- Required data remains unapproved for production: no approved `adjusted_nav` source; `acc_nav` remains research-only and must not impersonate `adjusted_nav`; unit/legacy NAV remains degraded.
- Key risks include upstream score look-ahead, QDII NAV/factor publication lag, survivorship, FX basis mismatch, dividend/split treatment because adjusted NAV is unavailable, and parameter risk from thresholds, cash, and buy amount choices.
- The idea appears reducible to a future tiny fixture with dated lagged `execution_score`, a minimal NAV date/price table, and explicit next-NAV execution expectations, but no fixture was implemented in this intake.
- The execution window reported this intake was read-only and did not run checker, pytest, backtest, fetch, backfill, pipeline, market/news/LLM, factor mining, optimization, shadow, or production flows, and did not write `data/**`, `results/**`, manifests, allowlists, pilot NAV CSV files, or `.gitignore`.
- Gate state and permission flags remain unchanged: `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Tiny Toy Fixture Spec: Research-Only DCA To T Bridge

- A separate execution window completed a read-only fixture specification for `Research-Only DCA To T Bridge`; no fixture, test, data, or result file was implemented.
- Future toy fixture purpose is limited to signal timing and next-available-NAV execution expectations: `execution_score` must be already lagged, `research_t_score = 100 - execution_score`, T signal dates remain `signal_date`, actions execute on the next available NAV date rather than same-day NAV, and non-triggering scores produce no action.
- Non-goals are explicit: no return credibility, alpha, drawdown, Sharpe, threshold quality, real fund tradability, real QDII timing, adjusted NAV coverage, fee/slippage realism, production readiness, or gate unlock.
- Minimal future inputs should be tiny score rows, toy NAV calendar rows, and expected action rows with explicit `fund_code`, `signal_date`, `execution_date`, NAV basis marker, `lag_status`, trigger expectation, and reason.
- Required timing cases include normal next NAV, missing NAV roll-forward, threshold no-trigger, unknown/unproven upstream lag rejected or marked unknown, and no-later-NAV unexecuted signal with no same-day fallback.
- Any future implementation must stay in test-only fixture paths such as `tests\test_research_dca_t_bridge.py` or a small `tests\fixtures\research_dca_t_bridge_toy\` fixture, and must not write `data/**`, `results/**`, manifests, allowlists, pilot NAV CSV files, or `.gitignore`.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav` is still unapproved, `acc_nav` remains research-only, and `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, `production_allowed=false`.

## Research-Only DCA To T Bridge Test-Only Entry Static Review

- A separate execution window completed a read-only static review of test-only entry points for `Research-Only DCA To T Bridge`.
- `scripts\research_dca_t_bridge.py` already exposes direct testable entry points: `dca_execution_score_to_research_t_score()`, `build_research_t_scores_from_scored()`, diagnostics with injectable `nav_df`, and `run_research_bridge()` for transformed `t_scores` wiring.
- For normal numeric in-range inputs, the bridge implements `research_t_score = 100 - execution_score`; tests should account for the existing coercion and clipping behavior on invalid or out-of-range values.
- The bridge does not expose its own pure `signal_date -> next available NAV date` mapper. Next-NAV execution behavior is delegated to `run_t_trading(...)`, so future coverage can use toy in-memory tests or monkeypatching unless a pure helper extraction is explicitly authorized.
- Minimal future toy fixture implementation can be tests-only, limited to `tests\test_research_dca_t_bridge.py` and optionally `tests\fixtures\research_dca_t_bridge_toy\`; no script refactor is needed for the first pass.
- This review was read-only and did not run tests, checkers, backtests, fetch, backfill, pipeline, market/news/LLM, factor mining, optimization, shadow, or production flows; did not write `data/**`, `results/**`, manifests, allowlists, pilot NAV CSV files, or `.gitignore`; and did not approve adjusted NAV, unlock gates, or create return evidence.

## Research-Only DCA To T Bridge Toy Test

- A separate execution window added a tests-only toy case in `tests\test_research_dca_t_bridge.py` confirming neutral `execution_score=50` transforms to `research_t_score=50` and produces no T action under tiny inline NAV data.
- Existing bridge tests already covered `80 -> 20`, `20 -> 80`, original score dates as `signal_date` keys, and next-NAV execution, so no duplicate fixture was added.
- Reported narrow verification command was `$env:PYTHONDONTWRITEBYTECODE='1'; python -m pytest tests/test_research_dca_t_bridge.py -p no:cacheprovider`, with result `19 passed in 12.11s`.
- Evidence remains research-only timing/plumbing coverage only. It is not return credibility, adjusted NAV approval, production/shadow approval, or gate unlock evidence.
- The execution window reported it modified only `tests\test_research_dca_t_bridge.py`; did not modify strategy scripts, docs, `data/**`, `results/**`, manifests, allowlists, pilot NAV CSV files, `.gitignore`, production/shadow/gate code; and did not run real backtest, fetch, backfill, pipeline, market/news/LLM, factor mining, optimization, shadow, or production flows.
- Gate state and permission flags remain unchanged: `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Framework Credibility Packet Direction Under Blocked Adjusted NAV Gate

- Current scheduling decision: separate framework credibility from real backtest result credibility.
- Real backtest result credibility remains blocked by the external adjusted NAV evidence gap: no approved adjusted NAV source, `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, and `missing_adjusted_nav_source` remains active.
- Framework credibility can still advance under the blocked gate by proving the framework rejects incomplete or ambiguous evidence, preserves timing boundaries, keeps permission flags false, and labels toy/research-only coverage correctly.
- Recommended next deliverable is a framework credibility packet, not a gate unlock attempt. It should summarize checker boundaries, blocked-gate behavior, toy timing/plumbing tests, source-contract rejection rules, and the distinction between framework evidence and return evidence.
- This direction is intended to produce an auditable engineering checkpoint while waiting for a future adjusted NAV evidence packet. It must not approve any adjusted NAV source, claim real return credibility, run real backtests, or enable factor mining, optimization, shadow, or production.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Framework Credibility Narrow Dynamic Evidence

- 2026-07-08 narrow DCA-to-T toy test was run: `python -m pytest tests/test_research_dca_t_bridge.py -p no:cacheprovider`; result: `19 passed in 5.16s`.
- Interpretation: this is only research-only timing/plumbing evidence, not return credibility.
- 2026-07-08 read-only credibility checker was run: `python scripts/check_backtest_credibility.py --format json`; exit code: `0`.
- Key credibility checker output: `status=BACKTEST_CREDIBILITY_BLOCKED`, `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3`.
- Credibility checker blockers include: `missing_adjusted_nav_source`, `unit_only_degraded_nav`, `qdii_universe_missing_nav`.
- Credibility checker detailed blockers include: `acc_nav_research_basis_only`, `no_approved_adjusted_nav_source`.
- 2026-07-08 read-only eligibility checker was run: `python scripts/check_backtest_eligibility.py --json`; exit code: `1`.
- Interpretation: the eligibility checker exit code was an expected blocked exit, not a framework failure.
- Key eligibility checker output: `status=BACKTEST_ELIGIBILITY_BLOCKED`, `eligible_for_research_backtest=false`, `eligible_for_production_backtest=false`, `gate_status=BACKTEST_CREDIBILITY_BLOCKED`, `adjusted_nav_complete_count=0`.
- Eligibility checker blockers include: `gate_status_blocked`, `missing_adjusted_nav_source`, `no_approved_adjusted_nav_source_contract`, `qdii_universe_missing_nav`, `unit_only_degraded_nav`, `unit_only_in_universe_blocker`.
- Four permission flags remain false: `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, `production_allowed=false`.
- Boundary: this evidence supports framework credibility / rejection capability only. It does not prove real backtest result credibility. It does not approve adjusted NAV source. It does not unlock gate. It does not permit optimization, shadow, or production.

## Framework Credibility Packet Human Signoff

- 2026-07-08 human factual checklist review passed for `docs/framework_credibility_packet.md`.
- Signoff scope is framework-only:
  - framework boundary
  - rejection capability
  - permission controls
  - research-only DCA-to-T timing/plumbing evidence
  - blocked checker output interpretation
- All factual checklist items were pass.
- This is not real backtest result credibility signoff.
- This is not adjusted NAV source approval.
- This is not gate unlock.
- This does not permit factor mining, optimization, shadow, or production.
- Current state remains:
  - `BACKTEST_ELIGIBILITY_BLOCKED`
  - `BACKTEST_CREDIBILITY_BLOCKED`
  - `adjusted_nav_complete_count=0`
  - `adjusted_nav_complete_codes=[]`
  - `factor_mining_allowed=false`
  - `optimization_allowed=false`
  - `shadow_allowed=false`
  - `production_allowed=false`
- Remaining blockers include:
  - no approved adjusted NAV source
  - `missing_adjusted_nav_source`
  - `no_approved_adjusted_nav_source_contract`
  - `qdii_universe_missing_nav`
  - `unit_only_degraded_nav`
  - `acc_nav_research_basis_only`
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated untracked work and was not included.

## AkShare Adjusted NAV Evidence Packet Spec

- 2026-07-09 committed docs-only spec:
  `863f2d0 Add AkShare adjusted NAV evidence packet spec`.
- File:
  `docs/akshare_adjusted_nav_evidence_packet_spec.md`.
- Purpose:
  defines offline evidence packet requirements for the AkShare / Tiantian /
  Eastmoney route.
- Current decision:
  - `route ready for adjusted_nav_source_contract review: no`
  - `feasible_now: no`
  - `feasible_after_evidence_packet: unknown`
  - `recommended next action: collect offline evidence packet for AkShare route`
- Important boundary:
  - This spec is not adjusted NAV source approval.
  - This spec is not adjusted_nav_source_contract approval.
  - This spec is not gate unlock.
  - This spec does not permit backtest, factor mining, optimization, shadow, or
    production.
- Current gate state remains:
  - `BACKTEST_ELIGIBILITY_BLOCKED`
  - `BACKTEST_CREDIBILITY_BLOCKED`
  - `adjusted_nav_complete_count=0`
  - `adjusted_nav_complete_codes=[]`
  - `factor_mining_allowed=false`
  - `optimization_allowed=false`
  - `shadow_allowed=false`
  - `production_allowed=false`
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not included in commit
  `863f2d0 Add AkShare adjusted NAV evidence packet spec`.

## Next Wave Fast Path - AkShare Evidence Packet Skeleton

- 2026-07-09 coordination checkpoint before pause: the framework credibility
  checkpoint is complete, human signoff is recorded, and the AkShare /
  Tiantian / Eastmoney evidence packet spec is committed.
- Current source decision remains unchanged: AkShare route is a candidate only;
  it is not an approved adjusted NAV source, not an
  `adjusted_nav_source_contract` approval, and not a gate unlock.
- Current gate state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`,
  `adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.
- Fastest next execution prompt should create only a docs-only skeleton under
  `docs/evidence_packets/akshare_adjusted_nav_candidate/`: `README.md`,
  `source_identity.md`, and `evidence_gap_log.md`.
- The skeleton must only index existing local evidence and gaps. It must not
  create CSV files, manifests, allowlists, pilot NAV files, data artifacts, or
  results artifacts.
- Forbidden next-wave work remains checker/pytest/backtest/fetch/backfill/probe/
  pipeline/market/news/LLM/factor mining/optimization/shadow/production and any
  approval of adjusted NAV source or gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work unless separately reviewed and explicitly included later.

## AkShare Evidence Packet Skeleton Created

- 2026-07-09 committed docs-only AkShare evidence packet skeleton:
  `8bc8f56 Add AkShare evidence packet skeleton`.
- Added three docs-only files under
  `docs/evidence_packets/akshare_adjusted_nav_candidate/`:
  `README.md`, `source_identity.md`, and `evidence_gap_log.md`.
- This skeleton records source-candidate identity and evidence gaps only. It
  does not add CSV files, manifests, allowlists, pilot NAV files, data
  artifacts, or result artifacts.
- No `data/**` or `results/**` files were written by the skeleton commit.
- No checker, pytest, pipeline, market/news/LLM, factor mining, optimization,
  shadow, production, data fetch, backfill, probe, or real backtest action was
  run for the skeleton commit.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not included in commit
  `8bc8f56 Add AkShare evidence packet skeleton`.
- Current source and gate state remains unchanged: AkShare is not approved,
  adjusted NAV source approval is not granted, and gate/source approval remain
  blocked / not approved.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`,
  `adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.

## AkShare Route Feasibility Review

- 2026-07-09 docs-only AkShare / local libraries route feasibility review was
  committed in `5d343e0 Document AkShare route feasibility review`.
- Review file:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/route_feasibility_review.md`.
- Key conclusion: AkShare / Tiantian / Eastmoney can only be candidate routes
  or transport candidates, and local libraries can only be tools, transports,
  or adapter candidates. They cannot replace a credible adjusted NAV source
  based on library names, endpoint names, local installation, or code
  accessibility.
- Minimum evidence still required before any credible adjusted NAV source
  review: source identity, license/terms, field dictionary, `adjusted_nav`
  semantics, dividend/reinvestment treatment, split/share-class treatment,
  FX/currency basis, QDII timing, frozen-universe coverage, checksum,
  read-only validation design, and `adjusted_nav_source_contract` review.
- Current source and gate decisions remain unchanged:
  - AkShare route approved source: no.
  - Local libraries approved source: no.
  - Adjusted NAV source approved: no.
  - Real backtest credibility: still blocked.
  - Gate unlock: no.
  - `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`.
  - `adjusted_nav_complete_count=0`.
  - `adjusted_nav_complete_codes=[]`.
  - `factor_mining_allowed=false`.
  - `optimization_allowed=false`.
  - `shadow_allowed=false`.
  - `production_allowed=false`.
- This memory update records the already committed review only. It does not
  approve AkShare, approve local libraries as sources, approve adjusted NAV,
  unlock any gate, authorize backtest/fetch/backfill/probe/checker/test/
  pipeline/market/news/LLM/factor mining/optimization/shadow/production, or
  authorize `data/**` or `results/**` writes.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not included.

## AkShare NAV Evidence Route Cutpoint And TODO

### Completed cutpoint

- `a060fc4`: recorded the AkShare evidence packet skeleton next step.
- `8bc8f56`: committed the three AkShare evidence packet skeleton files under
  `docs/evidence_packets/akshare_adjusted_nav_candidate/`.
- `adb7c058`: recorded the skeleton creation in `docs/project_memory.md`.
- `5d343e0`: committed the AkShare / local libraries route feasibility review.
- `7d7e37f`: recorded the route feasibility review in
  `docs/project_memory.md`.
- `docs/evidence_packets/**` has not been modified after the route feasibility
  review memory record.
- No `data/**` or `results/**` writes were made for this cutpoint, and no
  forbidden actions were run.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Prepare an offline evidence packet request template for the AkShare /
  Tiantian / Eastmoney route.
- The template should request source identity, endpoint/file identity,
  license/terms, field dictionary, `adjusted_nav` semantics,
  dividend/reinvestment treatment, split/share-class treatment, FX/currency
  basis, QDII valuation/publication/visible-date timing, frozen-universe
  coverage, sample checksum, read-only validation design, and
  `adjusted_nav_source_contract` review.
- Keep the template docs-only unless explicitly approved later.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.


## 2026-08-24 Mixed NAV / Policy-Industry / GP OOS Validation

- **confirmed (research-only, explicitly authorized):** 在冻结的 1,000 只基金、`unit_nav`
  only、严格 next-real-NAV 和 `2021--2022` / `2023--2024` / `2025--2026` 三个窗口上，
  完成 policy/industry-only、NAV-only、GP-only、NAV+policy/industry、NAV+GP 和完整
  mixed 对照；每个窗口重置初始现金，并使用 zero/base/stress 三档成本。
- **frozen inputs:** selected-code SHA-256 为
  `7a093a93f192b5df31368b7773d8790e27a11c174a9ab663416551a002953286`，NAV 内容清单
  SHA-256 为 `407c0b38d45775237c62d3938ce1d3c35db35a51ea38e5c31069d615167427a4`。
  GP 只使用冻结候选表达式 `log(abs(mom_1m))`；formula SHA-256 为
  `ccb6e2ebbb3b4df9b6bdba6676895d9c32712944360a5cccc968ff30fdd2b69b`，源文件和公式
  均未在 OOS 期间重新选择。
- **result:** 完整 mixed 相对每只基金实际平均 gross exposure 匹配的 buy-and-hold，
  base-cost 中位数增量在三个窗口均为 `0/0/0`；stress-cost 为
  `-0.1617/0/0` 个百分点。中位数为零主要来自现金/未触发门控，不构成 Alpha；
  mixed base mean 增量虽为 `+1.294/+(-0.756)/+0.979` 个百分点，但跨窗口中位数和
  正增量比例均未通过预注册条件。
- **component boundary:** GP-only 风险匹配中位数增量为
  `+3.590/-3.681/-5.350` 个百分点，NAV-only 为 `+6.486/0/0` 个百分点，
  policy/industry-only 为 `-1.868/-4.782/+0.471` 个百分点；没有一个组件在三个
  窗口稳定为正。2023--2024 NAV-only 平均 gross exposure 仅约 `0.59%`，说明门控
  过严/未触发造成的现金结果必须与真实收益分开解释。
- **formal status:** policy/industry 仍是 global as-of exploratory proxy（不是 1,000
  只基金的静态行业映射），GP 审核 decision 仍为 `pending`，因此 formal eligibility
  仍为 false；未注册因子、未解锁 Gate、未进入 shadow/production。
- **artifacts:** 结果目录为
  `tmp/mixed_factor_oos_20260824_r01/mixed`；`research_report.with_hash.json`
  SHA-256 为 `fc1a957236cbc2949d479d19eb8fc8153dfb154450a0258b6a0eae3ecbb66a6b`，
  `paired_summary.csv` SHA-256 为
  `bb6cb4f481608c080a2e800cc6aa8c31256d291c934b753d091cba0c43570081`，run manifest
  已独立复核产物哈希和脚本哈希。运行耗时约 28 分钟；主要瓶颈是逐基金严格 as-of
  NAV 快照，不是网络或交易账本。
- **decision:** 当前 mixed 不能称为可信稳定收益候选；禁止依据本轮 OOS 结果调阈值、
  重新挑 GP 表达式或扩展规模。下一步只做两件事：先完成 policy target/人工复核与
  GP candidate review，再在新冻结时间切分上独立重跑；若需提速，只能做等价缓存/向量化
  并用同一契约重放，不能改变因子、阈值或样本。
- **safety:** 本轮只写入 `tmp/**`，保持 `research_only=true`、`gate_unlock=false`、
  `shadow_allowed=false`、`production_allowed=false`，没有写入 `data/**` 或 `results/**`。

## 2026-08-25 Policy / GP Candidate Eligibility Review

- **confirmed (research-only, read-only review):** 按用户授权，对上一轮 mixed OOS 之后冻结的政策与 GP 资格材料做了独立静态复核；本轮只读取既有 manifest、派生队列、GP review 和 GP source，不抓取网络、不写入 `data/**` 或 `results/**`，不改变 Gate。
- **policy evidence:** v7 官方政策探针为 `20` 篇、`199` 条主张（`198 observed + 1 ambiguous`），全部 `target_status=temporary`，`target_id` 非空为 `0`；存在 `1` 条证据失配。评审队列仍为 `18` 条 `target_normalization_review`、`1` 条 `evidence_binding_review`、`1` 条 `empty_claim_set_review`，`signal_promotion_eligible=0`。强度分虽有 `199` 条，但没有人工复核字段或已批准状态。
- **policy mapping boundary:** v2 词典派生匹配为 `154/198` 条、`89.0%`（其中高置信 `148`、仅中置信 `6`），但这是关键词派生覆盖，不是稳定的 `target_id`、基金/行业映射或可交易标的绑定；语料仍为单一部委、约 `2024-01-02..2025-07-30`。因此政策因子仍不得进入正式收益验证、注册或 Gate。
- **GP candidate evidence:** 冻结源 `data/factor/ic/gp_evolve_2026-08-21_multiseed.json` 使用 `3` 个 seed（`7/42/2024`）、`43` 个 OOS 窗口、`24` 个月训练、`6` 个月测试、`20` 个 forward 观测。`log(abs(mom_1m))` 的机械 screen 为 `pass`，记录的 OOS 观测仅 `4` 个，平均 OOS IC `0.298055`、正 IC 比例 `100%`；它只依赖 `mom_1m`，不是独立于既有动量信号的证据。
- **GP approval boundary:** `data/research/gp_review_2026-08-21_multiseed.json` 的该候选 `decision=pending`、`approved_by` 为空，尚未完成批准或研究注册。机械 screen 通过不等同于人工批准；候选也没有达到足以支撑 `43` 窗口稳定性的记录密度。
- **mixed consequence:** 上一轮完整 mixed 相对实际平均 gross exposure 匹配的长期持有，base-cost 三个窗口中位数增量为 `0/0/0` pp，stress-cost 为 `-0.1617/0/0` pp；因此本次资格审查没有发现值得在同一契约下继续重跑的已批准因子组合。
- **decision:** 政策/行业 target 资格和 GP candidate review 均未闭合；本轮不启动新的独立 OOS，不调阈值、不重新挑表达式、不扩样，不注册因子，不进入 shadow/production。下一步只有在证据失配、target→行业/标的绑定、跨部委/跨年语料，以及 GP 候选的正式 review/独立稳定性条件全部闭合后，才重新冻结切分并重跑。
- **traceability:** policy v7 manifest SHA-256=`d750f310e0920fb219a7d257a0700708f70add11423ded756244b74bbd82b26e`；v7 review queue SHA-256=`5dcef181a75b1759908fe778c7b35a785f9d1971486ee6ce131ad654a963db5e`；target normalization v2 stats SHA-256=`a69353135f8961d2bb74f934c6f52994f3bdd7d84bbc5d4e5b200bc58b98554f`；GP source SHA-256=`aee4ee7e94fe15cf5f455adb92613c3cc750b4c9104139dbfc6280775c842b2f`；GP review SHA-256=`0b991f93c2b13553510658a4ac70893aa2101e4c561f169efee42f1792571a76`。
- **safety:** `research_only=true`、`gate_unlock=false`、`factor_mining_allowed=false`、`optimization_allowed=false`、`shadow_allowed=false`、`production_allowed=false` 保持不变；本轮仅更新本 memory 文档。

## 最新工作状态（2026-08-22，明日继续）

详见下方同日章节“2026-08-22 NAV 全基金扩展与脚本去重工作台”。该章节覆盖旧历史段落，当前有效结论如下：质量标准已冻结；本地 2,441 条记录中普通候选 2,316 条、技术阻断 125 条，但严格 `unit_nav` 研究队列仅 5/50；r01/r02 各 50 只 transport 已完成且均为 `HARVEST_COMPLETED_NO_ADMISSION`；固定 v2+预算仅作研究诊断。

明日从 r02 的 response hash、观测数、字段计数、覆盖和独立 truth audit 开始，再按最多 50 只建立下一轮 immutable transport round。不得把旧 `nav` 自动当作 `unit_nav`，不得放宽阈值、寻优、批准来源或解锁 Gate。

## 2026-08-22 NAV 全基金扩展与脚本去重工作台

本节记录今天对后续 NAV 日频 T 研究的最新状态；如与本文更早的“禁止抓取/禁止回测”历史段落冲突，以本节的明确范围和 Gate 控制为准。今天的工作仍是研究诊断，不代表来源批准、正式投资结论或生产授权。

### 已冻结的数据质量标准

标准实现于 `core/nav_quality_contract.py` 的 `FULL_FUND_RESEARCH_STANDARD`，并由 `core/nav_research_catalog.py` 的 `ResearchCohortConfig` 引用：

- return basis 固定为 `unit_nav_unadjusted_research_only`。
- 必须有明确的 `unit_nav` 列；不能用旧 `nav` 列静默替代严格队列的显式字段要求。
- NAV 值必须有限且为正；日期必须有效、唯一、严格递增。
- 至少 1,260 条观察、至少 5 年历史、最大日期缺口不超过 45 天。
- CSV SHA-256 与 sidecar SHA-256 必须存在并验证。
- 拒绝混合 `acc_nav` 或 `adjusted_nav`；不从 NAV 伪造 OHLCV/成交量指标。
- 来源身份、字段语义、as-of、覆盖范围、许可证和来源批准仍是独立审计项；transport 成功不等于 approved。
- 所有产物继续保持 `research_only=true`、`gate_unlock=false`、`optimization_allowed=false`、`shadow_allowed=false`、`production_allowed=false`。

普通 screening 仍可使用 252 条/3 年作为诊断候选口径，但不得把它当作严格全基金策略 cohort。

### 今日完成

- 新增冻结质量契约：`core/nav_quality_contract.py`。
- 在 `core/factor_utils.py` 新增统一的 `load_source_identified_nav_data()`，集中处理来源身份存在性和 45 天缺口过滤。
- 去除 `factor_oos_ic.py`、`tsfresh_asof_snapshots.py` 的重复加载实现，并更新以下调用方：`random_factor_baseline.py`、`refresh_approved_nav.py`、`update_tsfresh_oos.py`、`gp_ga_5_combos_10funds.py`、`ga_factor_combine.py`。
- `screen_nav_research.py` 的 screening summary/run manifest 已记录冻结标准和严格 cohort 结果。
- 聚焦测试 73 passed；相关脚本 `py_compile` 通过；`git diff --check` 通过。

### 全量本地筛选结果

筛选产物：`tmp/nav_research_screening_full_20260822/20260822T114237Z/`。

- 扫描 2,441 个 NAV 文件记录。
- 普通口径：2,316 个 `RESEARCH_CANDIDATE`，125 个 `BLOCKED`。
- 严格研究队列：仅 5 只合格，未达到要求的 50 只：`118001`、`003984`、`005660`、`161118`、`006392`。
- 主要阻断原因：旧文件的显式字段不是 `unit_nav`、观察数或历史年限不足、混合 `acc_nav`、sidecar 缺失，以及少数日期/解析问题。
- 已确认有来源身份记录的本地池约 200 只，其中约 154 只仍使用旧 `nav` 字段；这不是放宽标准的理由。

### Transport round 与固定 v2 诊断

- r01：`D:\tmp\nav_expansion_20260822_r01\`，50/50 transport 成功，状态 `HARVEST_COMPLETED_NO_ADMISSION`。
- r02：`D:\tmp\nav_expansion_20260822_r02\`，下一批 50/50 成功；与 r01 的离线比较产物为 `D:\tmp\nav_expansion_20260822_r02\comparison\round_comparison.json`，比较结论 `NO_TRANSPORT_IMPROVEMENT`。两批目标不重叠，因此该结论表示没有可比较的同目标 transport 改善，不表示数据语义已通过。
- r02 固定 v2 + 预算诊断：`D:\tmp\pure_indicator_t_v2_expansion_20260822_r02\nav_expansion_20260822_r02\`。
- r02 等权组合留出期（2021-01-01 至最新真实 NAV）收益：零成本 4.16%，基础成本 3.11%，压力成本 2.08%；基础成本最大回撤 -3.55%。
- 三种成本结果保持零成本 ≥ 基础成本 ≥ 压力成本；该结果只能作为研究诊断，不能回填到 approved 池。

### 明天待办（按顺序）

1. 先只读核查 r02 的 response hash、观测数量、字段计数、日期覆盖和失败原因；保留 r01/r02 不可变 round，不重复请求已完成目标。
2. 对 r02 做独立的 transport、identity、field semantics、as-of、coverage、hash、license 审计；明确记录未知项和阻断项。
3. 对严格队列继续按最多 50 只生成下一批 immutable transport round；每次改 manifest 前先运行 `compare_rounds.py`，不做无界抓取。
4. 只在显式 `unit_nav`、历史/缺口/哈希标准都通过后，把基金加入严格研究 cohort；来源身份存在不自动等于人工批准。
5. 严格 cohort 达到冻结数量后，按单基金顺序运行固定 v1、v1 增量/v2、预算版、买入并持有和空仓基准，并输出诊断期、验证期、留出期及 Top10 最好/最差基金原因。
6. 不寻优、不改阈值、不混用 `acc_nav`/`adjusted_nav`，不解锁 Gate，不写入 `data/**` 或生产路径。

### 明确不做

- 不把 2,316 个普通候选直接当作严格回测池。
- 不把旧 `nav` 自动重命名为已证明的 `unit_nav`。
- 不因 r02 回测结果良好而反向调整质量标准、信号参数或预算参数。
- 不提交、不 push、不进入 shadow/production。

## QDII 持仓穿透补数研究切点（2026-08-22）

- 本切点只记录独立研究模型 `qdii_fund_lookthrough_v1` 的有界补数尝试，保持
  `research_only=true`、`production_allowed=false`、`gate_unlock=false`；没有替换
  `qdii_fund_v1`，没有修改 Gate、生产配置、`data/**` 或 `results/**`。
- 新增并保留在工作树中的研究脚本和测试：
  `scripts/research_qdii_data_repair.py`、
  `scripts/research_qdii_fund_lookthrough.py`、
  `tests/test_research_qdii_data_repair.py`、
  `tests/test_research_qdii_fund_lookthrough.py`。
- 第一批临时轮次：
  - 持仓 `D:\tmp\qdii_data_repair_20260822_holdings_r01`：50 个目标，19 PASS、19 EMPTY_RESULT、12 个供应商调用错误，513 条标准化持仓，38 个原始响应快照。
  - 公告 `D:\tmp\qdii_data_repair_20260822_publication_r01`：50 个目标，47 PASS、3 个供应商列结构错误，3,106 条标准化公告记录。
  - 合并 `D:\tmp\qdii_data_repair_20260822_merge_r01`：513/513 条持仓按 `fund_code + report_period_key` 获得明确 `available_date`；输出 SHA-256 为 `c53d7420bed8c09aa0954126859cb48297bfee6562ffe558e31fb36f1ee0f50b`。
  - 底层行情 `D:\tmp\qdii_data_repair_20260822_bars_r01`：28 个目标全部传输失败，没有生成行情文件；失败统一为 EastMoney K 线端点的 `ProxyError`，不得转成 0。
- 传输诊断：Python `urllib` 发现 `127.0.0.1:7897` 的 ALL_PROXY，WinHTTP 为直连，Git 配置同一代理。固定 28 目标做过一次清空代理变量的直连重试，清单 SHA-256 仍为 `e0d0d0ad02360802a8a070edc8e7ea7bed1270532ca9cbdf19350ff32fdecee2`，结果仍为 0 PASS/28 ERROR；不再扩大重试或目标范围。
- 第二批临时轮次：
  - 持仓 `D:\tmp\qdii_data_repair_20260822_holdings_r02`：50 个目标，2 PASS、23 EMPTY_RESULT、25 个供应商调用错误，新增 80 条持仓。
  - 公告 `D:\tmp\qdii_data_repair_20260822_publication_r02`：50 PASS、1,841 条记录，但该批公告目标是另一段基金代码，不能与第二批持仓按相同 `batch_index` 直接配对。
  - 使用第一批公告全集重新合并到 `D:\tmp\qdii_data_repair_20260822_merge_r03` 后，第二批 80/80 条持仓获得明确发布日期；输出 SHA-256 为 `c905050741910f7053d6aba9899ce620a8a86f1bb388a195ec77f50ad3b7fba9`。
- 对补数脚本做了最小修复：国内债券 `.SH/.SZ` 后缀规范化；同一基金/报告期公告取最早发布日期；供应商响应成功但本地标准化失败时保留原始快照并标记 `NORMALIZATION_ERROR`。这没有掩盖供应商调用层的 `KeyError`。
- 验证已完成：补数与穿透测试 `16 passed`；画像路由和历史持仓 as-of 回归测试 `27 passed`；相关 diff `git diff --check` 通过。测试警告仅为既有 pandas 日期解析/类型警告。
- 研究报告生成命令在用户要求暂停时被中断，不能声称报告已生成或已完成评分；底层行情全失败，因此任何后续报告都必须显示 `missing_data` 并保持不可评分，不得补零。

### QDII 后续待办（暂停，等待重新开放数据获取权限）

- 在当前“禁止数据获取/回测/来源批准”的决策状态解除前，不运行新的网络采集、API、回测或报告生成。
- 重新开放后，先用 `D:\tmp\qdii_data_repair_20260822_merge_r01` 或 `merge_r03` 的固定输入恢复底层行情；只使用已记录的有界目标和经过审查的供应商路线，不扩大到未批准端点。
- 底层行情取得后，再以临时持仓和临时行情目录生成 `qdii_fund_lookthrough_v1` 研究报告，核对候选数、历史可见持仓数、行情覆盖数、缺失数、评分数和各子路由排名是否与实际文件一致。
- 重新验证来源文件哈希、报告 `research_only/production_allowed/gate_unlock` 标志、严格前瞻收益和缺失数据不补零规则；所需因子不齐的基金继续保持 `missing_data`/不可评分。
- 不将任何临时补数、AKShare 响应或研究排名提升为来源批准、真实回测可信度、Gate 解锁、shadow 或生产权限。

## QDII New-Fund Identity Cross-Check (2026-08-06, latest)

- A bounded AKShare cross-check was captured under
  `D:\tmp\qdii_new_fund_proof_20260806_round1`. The evidence snapshot is
  `evidence_snapshot.json`, SHA-256
  `3dcb2a01b7a626937dffd67d7dd61b077cbf0ec8a715d180061d81c60be753cf`;
  the report SHA-256 is
  `8eff423c318486e6dfcc7d21b45b33ea231e66b5b073ee2232b03008512affd7`.
  The reproducible helper is `scripts/prove_qdii_new_funds.py`; it accepts
  only an output root below `D:\tmp` and does not write `data/**` or
  `results/**`.
- The documented `fund_new_found_ths` call returned 252 rows for `全部`,
  149 for `发行中`, and 103 for `将发行`. The six codes
  `027450/027451`, `027755/027756`, and `028041/028042` were all present:
  the first and third pairs were in `发行中`, and the middle pair was in
  `将发行`. Their `fund_overview_em` rows show issue dates of 2026-07-27,
  2026-08-10, and 2026-07-24 respectively, with no成立日期/规模 value;
  their unit and accumulated NAV calls both returned zero rows. This is
  reproducible evidence of six newly issued, not-yet-established QDII share
  classes, not a missing local historical-NAV adapter.
- The current `fund_new_found_em` result had 6,630 rows and did not contain
  any of the seven targets. This negative result is retained as a scope
  cross-check only; it cannot override the direct THS new-issue matches or
  prove that a code is absent from the market.
- `028491` must be classified separately. `fund_info_ths` identifies it as
  `长盛环球行业混合(QDII)C`, type QDII, established 2026-07-29;
  `fund_overview_em` reports the same establishment date and the first
  `fund_open_fund_info_em` unit/accumulated NAV dates are also 2026-07-29
  (six rows through 2026-08-05). However, its issue date is 2010-04-19 and
  sibling A share `080006` has 3,851 NAV rows from 2010-05-26 through
  2026-08-05. Therefore `028491` is a new C share class of an existing QDII
  product, not a new underlying fund.
- The precise inventory conclusion is `6 NEW_ISSUE_LISTED` plus
  `1 NEW_SHARE_CLASS_OF_EXISTING_QDII`; the assertion “all seven are new
  underlying funds” is disproved by the `028491` sibling/2010 evidence.
  AKShare remains aggregator/comparison evidence only:
  `official_identity_proven=false`, `research_only=true`,
  `gate_unlock=false`, and `production_allowed=false`.

## QDII All-Candidate Bounded Harvest 2026-08-06 (historical; superseded by the 2026-08-07 checkpoint)

- The repository inventory identified `527` explicit QDII candidates from
  recorded names containing `QDII`; the candidates were split into 11 fixed
  batches (10 x 50 plus 27).
- Temporary harvest root:
  `D:\tmp\qdii_all_20260806_final`.
- All `527/527` candidates were included in the immutable target set. `524`
  selected bodies passed the declared host and response-hash transport checks;
  three targets were retained as body-route/WAF failures and were not retried
  through unobserved routes.
- Temporary staging produced `157` files meeting the mechanical unit-NAV
  history bar; `370` candidates were rejected, primarily for fewer than 1,260
  observations or less than five years of history. No dates were filled and no
  predecessor/share-class histories were joined.
- The helper's deterministic screening selected a `50`-code research cohort
  from the `157` mechanically eligible files. Strict truth audit readiness is
  `0/50`: transport and hash pass for the selected files, while identity,
  field semantics, as-of, coverage, and license remain `UNKNOWN`/`NOT_READY`.
- Candidate inventory SHA-256:
  `f32f92594bb546095336d47010c50297056fcc1a808fbd72e4848add84958aed`.
- Consolidated manifest SHA-256:
  `231a25b14d87b110d7d3fe2c712a9728f5c5b93255859084b6204f382fdf4037`.
- Consolidated staging SHA-256:
  `1a52d6bc7b9c320eb62e9c03bbeb2e956c5f06d6f18468314ed38920b48f1f7e`.
- Consolidated result SHA-256:
  `11914b3b17272e17202055e4898fab4920f0ecb6cbbdf077e681cb55c93280a8`.
- Repository writes were empty. `research_only=true`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false` remain unchanged.
- Verification: `tests/test_repair_qdii_history.py` passed `10` tests.
- This round expands temporary QDII transport/history coverage only. It does
  not approve a source, promote any CSV into `data/**`, claim official
  evidence readiness, or authorize a backtest Gate.

### User-Authorized Bounded Missing-NAV Harvest (2026-08-03)

- The user authorized a bounded read-only transport round for the six frozen-universe codes still lacking local NAV files: `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`.
- Round manifest: `D:\tmp\nav_sources_20260803_missing_frozen_r02_manifest.json`; input manifest SHA-256 is `e83be849b14e618f30356e67a1e9c85bec7d2269f44b0762cab8e633bbb4ec26`.
- Selected route for all six targets: `https://fund.eastmoney.com/pingzhongdata/{code}.js`; all six returned HTTP 200 with final host `fund.eastmoney.com`. Selected body SHA-256 values are retained in `D:\tmp\nav_sources_20260803_missing_frozen_r02\fetch_records.json`.
- The first round classified the bodies as `RESPONSE_PARSE_FAILED` because the endpoint returns JavaScript assignments, not JSON. The bounded harvester now supports only an explicitly declared `javascript_assignments` parser, mapping `Data_netWorthTrend` to `unit_nav` and `Data_ACWorthTrend` to `acc_nav`; it does not infer or emit `adjusted_nav`.
- Re-run output: `D:\tmp\nav_sources_20260803_missing_frozen_r02`; stable evidence SHA-256 is `3befb9916dd5395aad772726d2b3cf2f4e4ee4ff74667deb9cd6bcabf6bcdbba`; interface observation JSONL SHA-256 is `5fcd67c14ddedec00e230ffc2c2e7c3cc74214667f8e1d524f9b803c0db08412`; interface index SHA-256 is `da84431872caf88f018c40697ab661ba34b8c76ff91a402a1a428426beb2b7c1`.
- The round produced 1,074 explicit raw-field observations across 537 union dates. A staging-only converter produced six candidate CSVs and provenance files under `D:\tmp\nav_sources_20260803_missing_frozen_r02\staged_nav`, with 537 total rows, `return_basis=acc_nav_research_only`, `research_only=true`, `gate_unlock=false`, `production_allowed=false`, and `admission_status=NOT_ADMITTED`.
- Round comparison against `D:\tmp\nav_sources_20260803_missing_frozen_r01_fetch` is transport-only and returned `NO_TRANSPORT_IMPROVEMENT` with comparison SHA-256 `62e4721fc4f10127c20880610551120e7128af67f6dfbd86edfe46f18aad629d`; the parser improvement is recorded separately and does not promote the source.
- The repository `data/**`, `results/**`, allowlist, NAV manifest, and Gate state were not changed. The six policy rows remain `universe_missing_nav`; `026439` and `026647` still require identity/exclusion confirmation, and all six still require source/as-of review before any repository copy or admission decision.

### User-Authorized Bounded Missing-NAV Harvester Repair r03 (2026-08-03)

- The harvester skill and bounded helper were tightened before the retry. The
  manifest now requires a declared scope and preflights the JavaScript parser;
  selected-body hashes are checked before parsing; HTTP errors ending outside
  the host allowlist are classified as `FINAL_HOST_NOT_ALLOWED`; scorecards
  retain hash-verification status and raw NAV-field counts; and the round
  output explicitly keeps `optimization_allowed=false` and
  `shadow_allowed=false`. No JavaScript is executed and no NAV basis is
  promoted.
- Verification for this repair: `test_batch_fetch.py` passed `13` tests,
  `test_compare_rounds.py` passed `6` tests, and the requested project
  boundary passed `50` tests. The first non-elevated project-test attempt had
  `27` passes and `23` pytest `tmp_path` setup errors because the default
  temporary roots were access-denied; the successful rerun used the approved
  test-only permission boundary. This environment issue did not alter the
  source code or research outputs.
- The new immutable target manifest is
  `D:\tmp\nav_sources_20260803_missing_frozen_r03_manifest.json` with input
  SHA-256
  `f532a67be11dff3a05bc886ebd101182c87b5afaaf7fafeb04fe8f5ba1477f8e`.
  It contains exactly the six frozen codes `026207`, `026247`, `026292`,
  `026439`, `026647`, and `026704`, each on the already-known
  `fund.eastmoney.com/pingzhongdata/{code}.js` route.
- The bounded output is
  `D:\tmp\nav_sources_20260803_missing_frozen_r03`; fetch-record SHA-256 is
  `1df86f40316739345b5bf586a37aafc1c42f58872d33980fb838a3fa928f66ce`,
  stable-evidence SHA-256 is
  `b18eb1e6f78ae5ea745693d3b0b156149699256de0d690e0439870561a8fb107`,
  interface JSONL SHA-256 is
  `1abba885609b9b4d7c2e85f3eb25d5184fb028f736bee5e2b3eb8dea0e2de6a6`,
  and interface-index SHA-256 is
  `9029f925cf3467b85c0ff05b4cc069cb657f45044e244c6cbf0a74937d73293b`.
- All six targets returned HTTP 200 with final host `fund.eastmoney.com` and
  verified selected-body hashes. The declared parser emitted `1,084`
  explicit raw-field observations across `542` union dates: `542` mapped to
  `unit_nav` and `542` to `acc_nav`; `adjusted_nav` remained absent. The
  round status is `HARVEST_COMPLETED_NO_ADMISSION`, not source approval.
- Offline comparison against r02 is at
  `D:\tmp\nav_sources_20260803_missing_frozen_r03_compare_final\round_comparison.json`
  with SHA-256
  `a69d1c7adb1c402c80a5ba8ae9fa8ae4e9fa231c420bb47d6a422096432b4edc` and
  `comparison_status=NO_TRANSPORT_IMPROVEMENT`; all six transitions are
  `SUCCESS_BODY_CHANGED`, reflecting changed live response bytes rather than
  a route or admission improvement. The comparator's next action remains
  identity/field-semantics/as-of review.
- The six repository CSVs and metadata sidecars remain absent; no
  `data/**`/`results/**` path was written. Source identity, field semantics,
  historical as-of/publication timing, coverage, license, and source approval
  remain unresolved. Keep `research_only=true`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`. Next action is strict per-target evidence
  review or an explicitly authorized route repair; do not copy the temporary
  bodies into the repository.

## 2026-08-03 Local NAV Evidence-Gap Audit

- The explicitly scoped offline audit covered exactly `012922`, `017641`, and
  `021842` with `scripts/audit_nav_truth.py`, using local
  `data/historical/nav` CSV/sidecar bytes only and no official, transport, or
  as-of evidence records. It did not fetch, optimize, assemble a packet, or
  write `data/**` or `results/**`.
- The existing five-target official transport harvest was not repeated in this
  execution; the prior `r8` versus `r6` comparison remains
  `NO_TRANSPORT_IMPROVEMENT`.
- The immutable audit outputs are in
  `D:\\tmp\\nav_truth_audit_queue_20260803`:
  `audit_report.json`, `audit_summary.json`, `audit_rows.csv`, and
  `run_manifest.json`. The aggregate input hash is
  `3214d5f57b4554b53f2434666697b769820321ba62021c450fbd337708839b10`; the
  result hash is
  `5a0ed52bbb7adb1f5ea6aa03e9f31769d8360eed50c34b90ea607b762fa308a7`.
- The run found `target_code_count=3`, `ready_count=0`,
  `accepted_cohort_size=0/50`, and
  `cohort_status=BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`. Coverage failed the
  five-year threshold for all three local series: `012922` has 4.473740 years
  (`2022-01-11` to `2026-07-03`), `017641` has 3.241682 years
  (`2023-04-06` to `2026-07-03`), and `021842` has 1.938438 years
  (`2024-07-25` to `2026-07-03`).
- Per-code category status is `coverage=FAIL`, `hash=PASS`, and
  `transport=UNKNOWN`, `identity=UNKNOWN`, `field_semantics=UNKNOWN`,
  `as_of=UNKNOWN`, `license=UNKNOWN`. The local columns independently parse
  as `unit_nav` and `acc_nav`; no local `adjusted_nav` field was found, and
  neither `acc_nav` nor a local file was promoted to adjusted NAV.
- The run recorded `network_used=false`, `packet_assembled=false`,
  `repo_writes=false`, `research_only=true`,
  `backtest_credibility=BACKTEST_CREDIBILITY_BLOCKED`,
  `optimization_allowed=false`, `gate_unlock=false`, and
  `production_allowed=false`. `017641` is an explicit object of this audit
  only; it is not part of the personal research universe and is not a
  production candidate.
- Remaining evidence gaps are source identity/approval, adjusted-NAV field
  semantics, historical first-visible/publication and as-of evidence,
  transport records, and license/redistribution evidence. The scope decision
  remains unchanged: do not treat this local audit, `unit_nav`, or `acc_nav` as
  approved adjusted-NAV evidence, and do not unlock any Gate.
- Verification: the report assertions passed for the exact code set, status
  fields, non-network/non-write flags, per-code category statuses, and field
  separation. Relative to the audit manifest baseline, the only expected
  post-audit path change is this skill-document edit; no tracked or untracked
  `data/**` or `results/**` path was added or modified by this run.

## 2026-08-03 AKShare Bounded NAV Refetch

- At the user's request, a bounded AKShare research-only refetch covered
  exactly `012922`, `017641`, and `021842`. It used AKShare `1.18.81` through
  `fund_open_fund_info_em` against the known
  `fund.eastmoney.com/pingzhongdata/{code}.js` route, with six indicator calls
  and three deduplicated response bodies. The harvest output is
  `D:\\tmp\\nav_akshare_refetch_20260803`; its target-manifest hash is
  `e7ded42e1fcad52d03754749ec3b02182448faf461015e775f2263a4c17881ab`.
- All six responses returned HTTP 200 from `fund.eastmoney.com`. The retained
  response hashes were `860d464f3bed664d40150a7b5fd284d239bd68b1735fa3121ce4d39040f95c28`
  (`012922`), `bef7a67adcce2d00e870453d22436f670a68bf109da2935b9ba1c7624d17e4a2`
  (`017641`), and `dee2e2525e12d7242e757c4227608fd16b743b46f1c91671faea4886b1eeee2d`
  (`021842`). This is transport evidence only; AKShare/Eastmoney was not
  promoted to official source identity or adjusted-NAV semantics.
- The refetch did not close the history gap. All three start dates were
  unchanged; only the end date moved to `2026-07-30`, adding 19 newer rows per
  code. On every overlapping date, `unit_nav` and `acc_nav` matched the local
  CSV values exactly. The normalized temporary CSV hashes are recorded in
  `summary.json` and `comparison.json`.
- A second offline audit used the transport records and temporary integrity
  sidecars generated from the new CSV bytes. It returned `transport=PASS` and
  `hash=PASS` for all three, but `coverage=FAIL`, with
  `identity=UNKNOWN`, `field_semantics=UNKNOWN`, `as_of=UNKNOWN`, and
  `license=UNKNOWN`; `ready_count=0`, `accepted_cohort_size=0/50`, and
  `backtest_credibility=BACKTEST_CREDIBILITY_BLOCKED` remain unchanged. Its
  audit result hash is
  `b85f7e5749029afb9f9032de5b1b60913f89cf18b1ef59818af8cc164b8f4297`.
- The temporary integrity sidecars are not repairs to the original local
  sidecars and contain no source or semantic approval. The harvest and audit
  wrote only below `D:\\tmp`; `data/**`, `results/**`, Gate state, optimization,
  shadow, and production permissions were unchanged. `017641` remains an
  explicit audit object only, not a personal-universe or production candidate.
- The current AKShare endpoint begins at each fund's already-available history;
  repeated refetching cannot make these three funds satisfy
  `min_history_years=5`. A strict five-year cohort should expand or replace
  them with funds whose history predates `2021-07-04`. If these funds are
  retained, they require a separately defined short-history cohort and an
  explicit threshold decision; the minimum-history gate must not be lowered
  silently. Data added after `2026-07-03` has no independent historical
  visibility/as-of evidence and must not be used directly for the original
  historical as-of backtest.

## 2026-08-03 Research Optimizer Python Refactor

- Status: **research-code optimization implemented and focused verification
  passed; no real optimization result is trusted**. The project remains
  `BACKTEST_CREDIBILITY_BLOCKED`, with `optimization_allowed=false`,
  `shadow_allowed=false`, `gate_unlock=false`, and
  `production_allowed=false`.
- `scripts/factor_optimize.py` now evaluates central-difference candidates in
  bounded batches, keeps the maximization direction consistent across Adam,
  AdamW, and Momentum, and ensures the reported best ICIR is recomputable from
  the returned best weights. Input shape and optimizer-name errors fail early.
- `scripts/optimize_weights.py` now batch-evaluates random weight candidates,
  random baselines, and single-factor diagnostics while preserving the existing
  rounded Dirichlet weights and public call forms.
- `core/backtest/__init__.py` lazily loads modules that depend on script
  helpers. This preserves the public import names while allowing optimizer
  modules to be imported directly without a package-level circular import.
- Added synthetic parity coverage in
  `tests/test_optimizer_vectorization.py`: batch/scalar ICIR and IC parity,
  central-difference gradient parity, batched random-search result validity,
  Momentum direction, and best-weight consistency.
- Verification in this execution unit: optimizer tests **8 passed**; the
  combined affected optimizer/backtest suite **102 passed, 3 warnings**;
  modified optimizer modules and the new test passed `py_compile`; a synthetic
  microbenchmark measured the batched evaluator at **54.49x** for the tested
  shape. No CLI, data fetch, real parameter search, data/results write, Gate
  change, commit, or push occurred.
- CodeGraph was attempted before source inspection but returned `Transport
  closed`; narrow direct reads were used for the affected files. Residual risk:
  this is not a real-data performance result, the full repository suite was not
  used, and real-data optimizer behavior remains intentionally unverified until
  the research Gate is authorized.

## Total Return Synthetic Stage Scheduling Cutpoint

- 2026-07-10 current `HEAD` and `origin/master` are both
  `be4a9e85bcc9fd5c030c433a46b4e7a592994832` with ahead/behind `0/0`.
- Commit `be4a9e8 test: validate all QDII evidence chronology` closes the
  third fixture review's sole QDII chronology implementation blocker in
  `tests/test_total_return_transform_toy.py`.
- The independent final review exists locally at
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_toy_final_code_review.md`
  and records `PASS`, `49 passed`, and `45 subtests passed`. It states that
  the common chronology rule
  `economic <= publication <= visible <= observation` now applies before all
  QDII condition dispatch, including no-valuation holiday states.
- The final review report is currently untracked and has not been committed or
  pushed. Its reported verification was not rerun by this memory update.
- `packet_index.md` has not been closed out and still records the superseded
  third-review state with one QDII chronology change remaining.
- Therefore the synthetic contract-mechanics implementation is independently
  reported as passing, but the docs-only traceability closeout is still
  pending. Do not describe the packet index or repository evidence chain as
  fully closed until the final review report is committed and the index is
  updated.

### Pending work in required order

1. Terra performs the bounded docs-only closeout:
   - commit and push only the final independent review report;
   - update and separately commit only `packet_index.md` so it records the
     final `PASS`, `49 passed`, `45 subtests passed`, 4,000 positive property
     cases, and 1,250 negative property cases;
   - preserve the statement that this completes only the synthetic
     contract-mechanics stage and does not approve a real source, production
     transform, adjusted NAV, backtest, or Gate unlock.
2. Sol performs the high-difficulty next-stage design only after the docs-only
   closeout is complete:
   - define the minimum real-source evidence packet contract for official unit
     NAV, dividends, splits/conversions, source revisions, QDII publication and
     visibility timing, FX evidence, and inception-to-cutoff completeness;
   - do not fetch data, call an API, create a real sample, or execute a
     transform while designing the contract.
3. A separate independent Sol review must pass the real-source evidence packet
   contract before any Terra execution prompt may authorize a minimum read-only
   evidence probe.

### Current decision and authorization boundary

- `BACKTEST_ELIGIBILITY_BLOCKED` remains active.
- `BACKTEST_CREDIBILITY_BLOCKED` remains active.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.
- No real source, event source, transform, adjusted NAV, backtest result, or
  Gate is approved.
- Until the contract design and its independent review pass, no API call, data
  fetch, endpoint probe, real-data transform, backtest, CSV, manifest,
  allowlist, `data/**` write, or `results/**` write is authorized.
- Scheduling convention: Sol handles high-difficulty contract architecture,
  financial semantics, and independent risk review; Terra handles bounded
  implementation, documentation registration, fixed verification commands,
  and narrow commits.

## Total Return Synthetic Fixture Second Code-Review Cutpoint

- 2026-07-10 recorded the second independent code review of hardened synthetic
  total-return fixture commit
  `b40321be9a6e13b53e0615667f5ddf6c5efa6d47`, compared with
  `b3ae30c2758a0001eba34c1d9246183b144ad2e8`.
- The review report is
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_toy_second_code_review.md`.
- Result: `PASS_WITH_REQUIRED_CHANGES`.
- Allowed verification only:
  - `python -m py_compile tests\\test_total_return_transform_toy.py`: passed.
  - `python -m pytest tests\\test_total_return_transform_toy.py -q`:
    `41 passed`, `43 subtests passed`; pytest reported one cache-write warning
    caused by workspace permissions.
  - `git diff --check -- tests\\test_total_return_transform_toy.py`: passed.
- Seven fixture-only required changes remain:
  - independently trusted immutable audit provenance for strategy consumers;
  - complete cash dividend/payment/reinvestment time ordering;
  - one monotonic event/index timeline with actual same-time ordering proof;
  - QDII actual-valuation chronology and calculated staleness limits;
  - ledger-scoped FX entry/component uniqueness and overlay rejection;
  - typed immutable reinvestment/payment/direct-path evidence links; and
  - source/version-evidenced event journals for event-without-NAV paths.
- The initial first review's eleven required changes are not all closed. The
  hardened fixture remains synthetic and test-only. It does not approve a real
  source, real transform, adjusted NAV, backtest, coverage claim, or Gate.
- Do not begin real-data evidence collection. The only next action is a minimal
  fixture-only revision for those seven required changes, then the same allowed
  verification and another independent code review.
- This cutpoint does not fetch data, call an API, run a transform or backtest,
  write `data/**` or `results/**`, create CSV/manifest/allowlist/pilot NAV
  artifacts, approve a source, or unlock a gate.

## Total Return Synthetic Fixture Third Code-Review Cutpoint

- 2026-07-10 recorded the third independent convergence code review of
  synthetic total-return fixture commit
  `abc69e43aeb24b41daf7c41f639b1cdf26c7c53f`, compared with
  `746c9577e015a432c43fc7828e37fec70b80c56b`.
- The review report is
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_toy_third_code_review.md`.
- Result: `PASS_WITH_REQUIRED_CHANGES`.
- Allowed verification only:
  - `python -m py_compile tests\\test_total_return_transform_toy.py`: passed.
  - `python -m pytest tests\\test_total_return_transform_toy.py -q`:
    `48 passed`, `43 subtests passed`; pytest reported one cache-write warning
    caused by workspace permissions.
  - `git diff --check -- tests\\test_total_return_transform_toy.py`: passed.
- The five negative property loops remain at 250 cases each (1,250 total), and
  the four positive property loops remain at 1,000 cases each (4,000 total).
- Six of the second review's seven required changes are closed: trusted
  `VersionStore` recomputation, complete cash/direct reinvestment timing,
  unified event/index timeline, ledger-scoped FX de-duplication, typed
  payment/reinvestment evidence, and evidenced event journals.
- One fixture-only required change remains. In
  `evaluate_qdii_observation`, no-valuation domestic/overseas holiday states
  defer before validating the required
  `economic <= publication <= visible <= observation` chain. A reversed-time
  no-valuation holiday is therefore accepted as deferred. The minimal next
  revision must validate that chain for all QDII outcomes and add a targeted
  rejection test, while retaining defer/no-index behavior for valid holidays.
- The synthetic fixture has not completed its contract-mechanism stage. Do not
  design or collect real-source evidence, fetch data, run a transform, approve
  adjusted NAV, backtest, or re-evaluate a Gate. The only next action is the
  minimal fixture-only fix, the same limited verification, and another
  independent code review.
- This cutpoint does not fetch data, call an API, run a transform or backtest,
  write `data/**` or `results/**`, create CSV/manifest/allowlist/pilot NAV
  artifacts, approve a source, or unlock a gate.

### Total Return Transform Proof Contract Static Review

- 2026-07-10 independently reviewed
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`
  against `docs\adjusted_nav_source_contract.md`,
  `docs\akshare_adjusted_nav_evidence_packet_spec.md`, the direct-route
  decision, and this project memory.
- Review result: `PASS_WITH_REQUIRED_CHANGES`, recorded in
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_contract_static_review.md`.
- The review does not approve a source, formula, transform, adjusted NAV, real
  data, evidence packet, or toy fixture. It does not unlock any Gate.
- The blocking required changes are:
  - add a source-proven dividend receivable `R` and use
    `V = U * P + C + R`, so the ex-date to payment-date interval cannot create
    a false loss and payment cannot create a false gain;
  - close cash and automatic-reinvestment journals separately, including the
    official recognition, payment, reinvestment, currency, fee, tax, and
    fractional-unit rules;
  - define executable economic instants, NAV valuation state, baseline-day
    treatment, conservation checks for split/conversion/share-class events,
    and a missing-event-day-NAV rejection or deferred-valuation rule;
  - require timezone-aware `visible_datetime`, decision cut-off, source
    version/supersession history, QDII accept/defer/reject boundaries, and
    revision visibility before an as-of series is constructed;
  - define versioned canonical keys, official correction handling, complete
    currency/FX journals, and the distinction between a performance index and
    executable unit NAV;
  - add required future fixture cases for multi-day receivables, two-stage
    reinvestment, correction/withdrawal, missing NAV, same-day ordering, late
    QDII publication, and RMB NAV with embedded FX.
- Because required changes remain, the only next step is to revise the proof
  contract and obtain a new independent static review. Do not create or run a
  toy fixture before that re-review passes.
- Current state is unchanged:
  `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain
  active; `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- This review does not modify code, data, results, CSVs, manifests, source
  approvals, or Gate state. It does not run a test, checker, transform,
  backtest, fetch, probe, or API call.

### Total Return Transform Proof Contract Revision

- 2026-07-10 revised only
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`
  to implement all eleven required changes from the independent static review.
  The original review report remains unchanged.
- The revised candidate contract now requires a separate dividend receivable
  balance `R` and uses `V = U * P + C + R`; cash payment is `R- / C+`, and
  automatic/elected reinvestment is permitted only through an officially
  evidenced cash-intermediate or direct-receivable-to-unit journal.
- It adds timezone-aware economic, publication, visibility, and execution
  times; closing-state `t0`; post-event NAV valuation; versioned event/NAV
  keys with corrections, withdrawal, supersession, and as-of visibility rules;
  conservation of internal corporate actions; explicit external investor-flow
  separation; single-entry FX journals; and performance-index versus execution
  NAV rejection rules.
- The revised contract records validated events without a same-date index point
  where no compatible official NAV exists; it permits valuation only at the
  next compatible official NAV and forbids forward-fill or stale-NAV
  valuation.
- QDII domestic/overseas holiday, valuation-lag, delayed-publication, and
  stale-NAV conditions now have explicit index, signal, visibility, and
  staleness boundaries. The future fixture requirements now cover all eleven
  review gaps, including receivables, two-stage reinvestment, corrections,
  missing NAV, same-day order, `t0`, QDII cutoff, embedded-FX duplication,
  and index-as-execution rejection.
- The contract remains candidate-only. This revision does not approve any
  source, formula, transform, adjusted NAV, real-data sample, or fixture; it
  does not unlock any Gate or change allowed flags.
- The only next step is a second independent static review of the revised
  contract. A toy fixture remains prohibited until that review passes.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.
- This revision does not modify code, data, results, CSVs, manifests,
  allowlists, source approvals, or Gate state. It does not run a test,
  checker, transform, backtest, fetch, probe, or API call.

### Total Return Transform Proof Contract Second Static Review

- 2026-07-10 independently re-reviewed the revised
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`
  against its first static review, `docs\adjusted_nav_source_contract.md`,
  `docs\akshare_adjusted_nav_evidence_packet_spec.md`, and this project
  memory.
- Result: `PASS_WITH_REQUIRED_CHANGES`, recorded in
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_contract_second_static_review.md`.
  The re-review finds all eleven required changes from the first review closed:
  receivable `R` wealth accounting, cash/reinvestment journals, economic-time
  ordering and `t0`, compatible event-conservation bridges, missing-NAV
  handling, version and visibility fields, QDII rules, identity/supersession,
  one-time FX, index-versus-execution separation, and the required fixture
  inventory.
- The re-review also finds the formula, prose, rejection table, and fixture
  list consistent, and confirms that internal-event conservation is correctly
  limited to compatible before/after event valuation bases rather than ordinary
  market-price movement.
- One high-severity no-look-ahead closure remains: the contract must explicitly
  separate a retrospective `performance_economic_series` from a
  `strategy_as_of_series(cutoff)`, reject an economic-performance or mixed
  series as a strategy input, and require a delayed-publication plus correction
  fixture proving an earlier strategy decision cannot see later-visible facts.
- The only next step is to revise that proof-contract requirement and obtain
  another independent static review. Do not design, create, or run a tiny
  synthetic fixture unless that future review passes.
- This second review does not approve an official source, event source,
  formula, transform output, adjusted NAV, real data, backtest, source
  approval, or Gate. `BACKTEST_ELIGIBILITY_BLOCKED` and
  `BACKTEST_CREDIBILITY_BLOCKED` remain active;
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- This review does not modify code, `data/**`, `results/**`, CSVs, manifests,
  allowlists, or the proof contract or first review report. It does not run a
  test, checker, transform, backtest, fetch, probe, or API call.

### Total Return Transform Proof Contract Series-Separation Revision

- 2026-07-10 revised only
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`
  in response to the one high-severity no-look-ahead finding in the second
  static review. Neither static review report was modified.
- The candidate contract now defines two labelled data products:
  `performance_economic_series`, an after-the-fact economic performance,
  audit, and reconciliation output marked `series_purpose=performance_only`;
  and `strategy_as_of_series(cutoff)`, the sole strategy input, whose cutoff
  is a timezone-aware `decision_cutoff_datetime`.
- `performance_economic_series` may use confirmed authoritative latest
  versions and restate an earlier economic point with a later correction, but
  it is prohibited as a signal, factor, decision, order, or execution input.
  A strategy consumer must reject that performance-only product, a mixed or
  unlabelled series, and any series lacking its cutoff, version-selection
  evidence, or source snapshot identity.
- `strategy_as_of_series(cutoff)` selects only NAV/event versions with
  `first_visible_datetime <= cutoff`, retains the visible predecessor before a
  correction is visible, and admits a correction only from that correction's
  own visibility time. Every historical decision must use its own cutoff; a
  final-cutoff history cannot rebuild early signals. Execution price remains
  subject to separately proven official `unit_nav` execution rules.
- The future fixture requirement now includes `T0` original economic time,
  `T1` first publication/visibility, a `T2` strategy decision, a `T3`
  correction to `T0`, and a later `T4` cutoff. Final performance history may
  reflect the correction, but `strategy_as_of_series(T2)` must retain the old
  visible version, `strategy_as_of_series(T4)` may select the correction, and
  delayed publication remains unavailable before its own visibility time.
- This remains a candidate contract revision. It approves no source, formula,
  transform, adjusted NAV, fixture, real data, backtest, or Gate change.
  `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain
  active; `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- The only next step is a third independent static review of this revised
  contract. Do not design, create, or run a tiny synthetic fixture unless that
  review passes.
- This revision does not modify code, `data/**`, `results/**`, CSVs, manifests,
  allowlists, sources, reviews, or Gate state. It does not run a test, checker,
  transform, backtest, fetch, probe, or API call.

### Total Return Transform Proof Contract Third Static Review

- 2026-07-10 independently reviewed the series-separation revision in
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`
  against both prior reviews, `docs\adjusted_nav_source_contract.md`,
  `docs\akshare_adjusted_nav_evidence_packet_spec.md`, and this project
  memory.
- Result: `PASS`, recorded in
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_contract_third_static_review.md`
  by single-file commit `64c0d5e docs: third review total return transform`.
  The current static-review stage is complete; this is not transform, source,
  formula, adjusted NAV, real-data, backtest, or Gate approval.
- The review closes the second review's only remaining no-look-ahead issue.
  `performance_economic_series` is retrospective and
  `series_purpose=performance_only`; `strategy_as_of_series(cutoff)` is the
  sole strategy product, requires its timezone-aware cutoff, visibility-based
  version selection, and source snapshot identity. Consumers reject unlabelled
  or mixed series, performance-only series, incomplete identity evidence,
  final-cutoff reconstruction, early correction backfill, and
  `total_return_index` as an execution price.
- The required future `T0` / `T1` / `T2` / `T3` / `T4` fixture case remains
  consistent: final performance history may restate `T0`, but the historical
  `strategy_as_of_series(T2)` retains the version visible at `T2`; the
  correction becomes selectable only at a later eligible cutoff. The prior
  `U` / `P` / `C` / `R`, dividend/reinvestment, missing-NAV, QDII, FX, and
  execution-unit-NAV controls remain closed.
- `docs\evidence_packets\akshare_adjusted_nav_candidate\packet_index.md` was
  updated by single-file commit `83e0b40 docs: index third transform contract
  review` to register the review and preserve the authorization boundary.
- The next possible step is only a separately authorized tiny synthetic
  fixture; it is not automatically authorized by this pass. Do not approve or
  use a real source, formula, transform, adjusted NAV, backtest, or Gate.
  `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain
  active; `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- This review does not modify the proof contract, prior reviews, code,
  `data/**`, `results/**`, CSVs, manifests, sources, or Gate state. It does
  not run a fixture, test, checker, transform, backtest, fetch, probe, or API
  call.

### Total Return Transform Synthetic Fixture

- 2026-07-10 added and ran the separately authorized, self-contained
  synthetic fixture `tests\test_total_return_transform_toy.py` in single-file
  commit `b5f335b test: add total return transform synthetic fixture`.
- The fixture uses only `SYNTH_*` identifiers, standard-library `Decimal`
  accounting, and no network, data file, result, CSV, manifest, cache, or real
  source. It is a test-only executable specification, not a production
  transform.
- It covers 30 test methods (25 parameterized rejection subcases), including
  `U * P + C + R` ledger accounting, receivable/payment/reinvestment paths,
  split/conversion conservation, same-day ordering, baseline state, no-NAV
  event deferral, version/supersession visibility, QDII timing, one-time FX,
  and performance versus strategy/execution consumer boundaries.
- Fixed-seed property checks use `random.Random(20260710)`: 1,000 no-event
  NAV paths, 1,000 dividend/payment/reinvestment paths, 1,000 split paths,
  and 1,000 version-visibility cutoffs, for 4,000 property-loop cases total.
  Failure messages include the seed, case index, and generated input.
- Commands and result:
  `python -m py_compile tests\test_total_return_transform_toy.py` passed;
  `python -m pytest tests\test_total_return_transform_toy.py -q` passed with
  `30 passed, 1 warning, 25 subtests passed`; and
  `git diff --check -- tests\test_total_return_transform_toy.py` passed. The
  one pytest warning is an existing `.pytest_cache` permission warning; it did
  not affect fixture execution.
- The fixture exposed no contract ambiguity within its specified synthetic
  mechanics. It does not approve a real source, formula, transform, adjusted
  NAV, real-data result, backtest, or Gate. `BACKTEST_ELIGIBILITY_BLOCKED` and
  `BACKTEST_CREDIBILITY_BLOCKED` remain active; `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.

### Total Return Transform Synthetic Fixture Independent Code Review

- 2026-07-10 independently reviewed the completed test-only fixture
  `tests\test_total_return_transform_toy.py` against
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`.
  Neither the fixture nor the contract was modified by this review.
- The fixture's initial limited run was `30 passed`, `25 subtests`, and 4,000
  fixed-seed property-loop cases. This is useful synthetic-mechanics evidence,
  but it is not complete coverage of the proof contract.
- Review result: `PASS_WITH_REQUIRED_CHANGES`. The report records 11 open
  required changes covering selected-version evidence, immutable provenance,
  event and reinvestment ordering, publication/visibility ordering, complete
  ledger chronology, QDII rule execution, withdrawal/supersession, FX
  evidence, reinvestment evidence, unproven NAV injection, and adversarial
  property coverage.
- The report was committed as a single-file documentation change:
  `48176ae docs: review total return synthetic fixture`, containing only
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_toy_code_review.md`.
- Its packet-index registration was committed separately:
  `7b64cd8 docs: index total return fixture code review`, containing only
  `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md`.
- The only next work is a test-only revision of
  `tests\test_total_return_transform_toy.py`; do not create a production
  module, add an external dependency, or introduce a general framework for
  these evidence-model changes. After revision, rerun only the limited fixture
  tests and obtain a second independent code review before any further step.
- Do not enter real-data evidence collection, source approval, transform
  execution, real backtest, or Gate review. Gate state and allowed flags are
  unchanged: `BACKTEST_ELIGIBILITY_BLOCKED`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.
- This review record does not run a test, checker, interface, transform,
  backtest, fetch, probe, or API call. It does not write `data/**`,
  `results/**`, CSVs, manifests, or source evidence.

## Total Return Transform Proof Contract Cutpoint

- 2026-07-10 committed docs-only total-return transform proof contract:
  `d64a442 docs: define total return transform proof contract`.
- Commit `d64a442` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_proof_contract.md`.
- The contract defines the candidate proof obligations for the official
  `unit_nav` plus official corporate-action-event route. It is not a transform
  approval, source approval, formula approval, adjusted NAV approval, or real
  data evidence record.
- It requires official identity, terms/publication, field-definition, and
  version evidence for `unit_nav`; separate official evidence for dividends,
  splits/conversions, and share-class events; and treats aggregation interfaces
  only as transport or cross-checking evidence.
- It fixes the future accounting model as a recomputable holdings-and-cash
  ledger with explicit initial units, cash, baseline value, symbolic index base,
  event movements, and a `total_return_index` calculated from post-event
  holdings, cash, and `unit_nav`. It does not approve any real formula.
- Dividend proof must distinguish record date, ex-date, payment date,
  reinvestment date, and reinvestment price. No automatic ex-date reinvestment
  at NAV is assumed. Split/conversion ratio direction, same-day event sequence,
  cash, fractional units, fees, taxes, and share-class identity must be proven.
- `acc_nav` cannot be used to infer missing events, event order, conversion
  ratios, or reinvestment prices.
- The contract separates `economic_date` from `publication_datetime` and
  `visible_date`: economic dates may construct returns, while signals may use
  an input only on or after proven visibility. NAV date, announcement date, or
  file modification time cannot substitute for visibility proof.
- QDII proof must establish the RMB share-class FX basis; an RMB NAV that
  already embeds FX cannot receive a second FX layer. Overseas holidays,
  domestic holidays, valuation lag, delayed publication, and stale NAV must be
  classified. Missing `publication_datetime` keeps the fund blocked.
- No-event interface output is not no-event proof. Each fund/share class needs
  inception-to-cutoff coverage or authoritative no-event proof for every event
  class. `012922` and `021842` remain future minimum pilot identifiers only;
  `026207`, `026247`, `026292`, `026439`, `026647`, and `026704` remain
  coverage blockers and were not supplemented.
- The contract defines future tiny-synthetic-fixture invariants for no-event
  equivalence, dividend wealth continuity, split wealth preservation, same-day
  order, required rejection conditions, visibility timing, duplicate/conflict
  rejection, and non-positive NAV rejection. This round creates no fixture and
  uses no real sample.
- 2026-07-10 committed docs-only packet-index registration:
  `ea92fcd docs: index total return transform proof contract`.
- Commit `ea92fcd` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md`.
- The packet index marks the contract as candidate-only with static review
  pending. It records that static review is the only next step; only after that
  review may a separately authorized tiny synthetic fixture be considered.

### Current decision state

- No data source, event source, formula, transform output, or adjusted NAV is
  approved.
- `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain
  active.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.
- This cutpoint did not run tests, checker, pipeline, backtest, fetch, probe,
  backfill, or data validation. It did not create real-data samples, CSVs,
  manifests, allowlists, pilot NAVs, `data/**`, or `results/**` files.

### TODO - allowed next work only

- Only static review of
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_proof_contract.md`
  is allowed next.
- After that review passes, consider only a separately authorized tiny
  synthetic fixture; do not proceed directly to real data, a transform run,
  source approval, real backtest, or gate re-evaluation.

### Explicit non-TODO / forbidden next work

- No interface call, data fetch, probe, backfill, real-data sample capture, or
  transform execution.
- No checker, pytest, pipeline, backtest, factor mining, optimization, shadow,
  or production flow.
- No CSV, manifest, allowlist, pilot NAV, `data/**`, or `results/**` write.
- No source approval, adjusted NAV approval, formula approval, or gate unlock.

## Direct Adjusted NAV Route Decision Cutpoint

- 2026-07-10 docs-only investigation decision is recorded in
  `docs\evidence_packets\akshare_adjusted_nav_candidate\direct_adjusted_nav_route_decision.md`.
  It does not run an interface query, probe, fetch, backfill, transform,
  checker, test, or backtest; it does not write `data/**` or `results/**`.
- Eastmoney/AkShare is rejected as a direct adjusted NAV source:
  `fund_open_fund_info_em` is upstreamed from Eastmoney `pingzhongdata`,
  `Data_netWorthTrend` is unit NAV, and `Data_ACWorthTrend` is accumulated NAV
  rather than adjusted NAV. For `012922` and `021842`, the investigated route
  does not provide `adjusted_nav`, `publication_datetime`, or `visible_date`.
- AkShare `fund_fh_em` and `fund_cf_em` remain only unproven future event
  candidates for a self-built transform. qstock `FundMNHisNetList` is
  Eastmoney-sourced and is not independent verification.
- Tushare is rejected as the sole direct total-return basis. Its official
  `fund_nav` definition of `adj_nav` is only "复权单位净值"; the public material
  does not prove the formula, cash-distribution reinvestment, split/conversion
  treatment, adjustment base, historical revision rule, or QDII
  `publication_datetime` / `visible_date` semantics. `ann_date` and `nav_date`
  are dates only and cannot stand in for those timing fields.
- Local environment evidence records `token_configured=true` but query outcome
  `permission_or_api_error`; no token is recorded. `012922.OF` and `021842.OF`
  coverage remain unverified, and the other six in-scope missing codes were
  not queried. Purchasing or upgrading Tushare permission is not recommended
  for this main line because it cannot close the semantic gaps.
- Stop scanning OpenBB, Baostock, yfinance, and similar libraries with no
  direct domestic-public-fund NAV route. The next candidate only is official
  unit NAV plus official dividend events plus official split/conversion events
  plus a documented reproducible total-return transform. It is not approved.
  QDII `visible_date` mapping must be independently established; `nav_date`
  cannot replace it.
- This decision leaves `BACKTEST_ELIGIBILITY_BLOCKED` and
  `BACKTEST_CREDIBILITY_BLOCKED` in force. `adjusted_nav_complete_count=0`,
  `adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`. No source is approved and no Gate is unlocked.

## Backtest Credibility Guard Main-Chain Closure Cutpoint

- 2026-07-09 recorded main-chain closure cutpoint for backtest credibility
  guard coverage after the trading engine output guard.
- Completed main-chain coverage:
  - `core/backtest/engine.py`.
  - `core/backtest/report.py`.
  - `core/backtest/data.py`.
  - `core/metrics.py`.
  - `core/trading/engine.py`.
  - `api/server.py`.
  - `scripts/pipeline.py`.
  - `scripts/unified_backtest.py`.
  - `scripts/selection_backtest.py`.
  - `scripts/_backtest_common.py`.
- Covered directions:
  - NAV basis explicitness.
  - as-of / lookahead guard.
  - metadata propagation.
  - report/API/script output blocked markers.
  - trading engine output blocked markers.
- Second closure audit conclusion:
  - Main real backtest / API / trading output chain is covered with
    credibility guard metadata.
  - Remaining entries without unified markers are primarily research /
    analysis / optimization / IC/factor evaluation / data tooling scripts.
  - Do not expand another code cut across all research scripts now; the
    disturbance surface is too large for low credibility benefit.
  - If future work must continue, the only candidate next cut is
    `scripts/policy_pool_backtest.py`, because its name is the easiest
    remaining entry to misread as a formal backtest output.
- This cutpoint is not a real backtest, not source approval, and not a gate
  unlock.
- This cutpoint does not create CSV, manifest, allowlist, or pilot NAV
  artifacts.
- This cutpoint does not run data fetch, backfill, probe, import validation,
  checker, pytest, pipeline, API calls, or any real backtest.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- No `data/**` or `results/**` writes are part of this cutpoint.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

## Legacy Backtest API Credibility Metadata Cutpoint

- 2026-07-09 committed legacy backtest API credibility metadata exposure:
  `cd72d529517bc266199e3f00e8b4868ab76d1b70 fix: expose legacy backtest API credibility metadata`.
- Commit `cd72d529517bc266199e3f00e8b4868ab76d1b70` contains only:
  `api/server.py`.
- The commit only changes the successful response construction areas for:
  - `/api/backtest/run`.
  - `/api/backtest/compare`.
- `/api/backtest/run` now exposes these credibility fields at the top level
  and inside `metrics`:
  `backtest_credibility`, `source_approval_status`, `gate_unlock`,
  `production_allowed`, `research_only`.
- `/api/backtest/compare` now exposes the same credibility fields at the top
  level, inside `strategy_a`, inside `strategy_b`, and inside each strategy's
  `metrics`.
- The commit does not change return-rate formulas or metric calculation
  formulas.
- This memory cutpoint did not call the API.
- This is not a real backtest.
- This is not source approval.
- This is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability clarification, or docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Dual Backtest Credibility Metadata Exposure Cutpoint

- 2026-07-09 committed the seventh code safety refactor:
  `a6cb7310c829eb17c6ee925ab9a6f1a4f528ded3 fix: expose dual backtest credibility metadata`.
- Commit `a6cb7310c829eb17c6ee925ab9a6f1a4f528ded3` contains only:
  `api/server.py`.
- The refactor scope is limited to the `/api/backtest/dual`
  `api_backtest_dual` response construction area.
- Domestic and QDII summary plus `months[]` now pass through credibility,
  source, gate, and NAV basis metadata.
- Blend summary and `blend.months[]` now expose conservative blocked /
  non-production metadata.
- The commit did not change return, annualized return, win-rate, drawdown, or
  blend weight calculation formulas.
- No API was called.
- This commit is API metadata exposure / credibility guard only.
- This commit is not a real backtest, does not approve any source, and does not
  unlock any gate.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No API call.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Unified Backtest API Credibility Metadata Exposure Cutpoint

- 2026-07-09 committed unified backtest API metadata exposure:
  `707ebae769f06f20cdaf56d123b99ee03ced6ed6 fix: expose unified backtest credibility metadata`.
- Commit `707ebae769f06f20cdaf56d123b99ee03ced6ed6` contains only:
  `api/server.py`.
- The code change is limited to the `/api/backtest/unified`
  `api_backtest_unified` response construction block.
- `summary` now exposes:
  - `backtest_credibility`.
  - `source_approval_status`.
  - `gate_unlock`.
  - `production_allowed`.
  - `research_only`.
  - `return_basis`.
  - `nav_basis_used`.
  - `degraded_reason`.
- `months[]` now exposes:
  - `backtest_credibility`.
  - `source_approval_status`.
  - `gate_unlock`.
  - `production_allowed`.
  - `research_only`.
  - `return_basis`.
  - `nav_basis_used`.
  - `degraded_reason`.
- `months[]` also passes through these NAV basis metadata fields when present:
  - `selected_fund_nav_basis`.
  - `return_basis_by_code`.
  - `nav_basis_used_by_code`.
  - `degraded_reason_by_code`.
- The change does not alter return, annualized return, win-rate, or drawdown
  formulas.
- This round did not call the API.
- This commit is API metadata exposure / credibility guard only.
- This commit is not a real backtest.
- This commit does not approve any source.
- This commit does not unlock any gate.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  implementation gap planning, docs-only API metadata traceability planning,
  docs-only return-basis clarification, or docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  API call, data fetch, probe, backfill, import validation, CSV / manifest /
  allowlist / pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No API call.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Rest Stop - Local Library Evidence Matrix And TODOs

- 2026-07-10 rest-stop memory update after the local-library cross-route
  evidence matrix work.
- Latest pushed HEAD reported by operator:
  `91a5ffbfb2fb519812d6d75982ce8e211b318bbe docs: add local library cross-route evidence matrix`.
- Commit `91a5ffbfb2fb519812d6d75982ce8e211b318bbe` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/local_library_cross_route_evidence_matrix.md`.
- The commit adds a docs-only matrix covering AkShare, Tiantian, Eastmoney,
  local libraries, adapters, transport routes, pandas, and multi-library
  consistency checks.
- The matrix records that these routes can support route feasibility,
  tooling/transport review, and consistency support only. They do not replace
  source identity, field semantics, license / usage-right evidence, coverage,
  checksum / reproducibility, timing proof, independent source approval, or
  later gate review.
- `pandas` remains a processing/tooling layer only. It is not an adjusted NAV
  source route.
- AkShare, Tiantian, Eastmoney, local libraries, adapters, and transport layers
  remain route candidates only. They are not approved adjusted NAV sources.
- The operator reported `git push origin master` succeeded and that
  `origin/master` now points to the same commit as local `master`:
  `91a5ffbfb2fb519812d6d75982ce8e211b318bbe`.
- The packet-index follow-up was completed as a separate single-file commit:
  `ac2e121636684bdff6891f3ce2ebebedd2d2c81b docs: index local library cross-route evidence matrix`.
- Commit `ac2e121636684bdff6891f3ce2ebebedd2d2c81b` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md`.
- `git push origin master` for `ac2e121636684bdff6891f3ce2ebebedd2d2c81b`
  succeeded. Local `HEAD` and `origin/master` now point to the same commit.
- Before that push, local `master` was ahead of `origin/master` by 68 commits.
  The operator reported the pushed range did not contain committed `data/**` or
  `results/**`, did not include the unrelated
  `docs/backtest_result_artifact_manifest_schema.md`, and did not show
  sensitive-path or sensitive-term hits in the read-only pre-push review.
- Dirty / untracked workspace items still exist and remain outside this
  rest-stop memory update.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, commit, push, or process them.

### Completed docs-only item

- `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md` now
  registers `local_library_cross_route_evidence_matrix.md` and its evidence
  boundaries.
- This was completed by the single-file commit
  `ac2e121636684bdff6891f3ce2ebebedd2d2c81b` and is no longer a TODO.

### Current decision state

- AkShare route approved source: no.
- Tiantian / Eastmoney route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Source approval status: `not_approved`.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### Next mainline condition

- Obtain qualified offline adjusted NAV source evidence before any real
  backtest credibility work.
- Until evidence arrives or explicit read-only evidence-collection authority is
  granted, pause further expansion of code guards.
- If offline source evidence arrives, do docs-only intake against the existing
  evidence packet templates. Intake alone must not approve a source or unlock a
  gate.
- Any future source approval must separately establish source identity,
  endpoint / file identity, license / usage rights, field dictionary,
  adjusted NAV semantics, dividend / reinvestment semantics, split /
  share-class handling, QDII timing, coverage proof, checksum /
  reproducibility, and an explicit approval decision.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No API call.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest Credibility Report Metadata Exposure Cutpoint

- 2026-07-09 committed the fifth code safety refactor:
  `c26a2fc01b8b1556bf639a5df39759055858ae74 fix: expose backtest credibility metadata in reports`.
- Commit `c26a2fc01b8b1556bf639a5df39759055858ae74` contains only:
  `core/backtest/report.py`.
- Refactor scope:
  - `print_summary()` displays `backtest_credibility`.
  - `print_summary()` displays `source_approval_status`.
  - `print_summary()` displays `gate_unlock`.
  - `print_summary()` displays `production_allowed`.
  - `print_summary()` displays `research_only`.
  - When available, `print_summary()` displays a compact
    `return_basis` / `nav_basis_used` / `degraded_reason` summary.
  - `save_csv()` will write these metadata fields to `summary.csv` in future
    runs.
  - `fund_details.csv` extends basis fields only when basis metadata can be
    obtained by `code`.
  - This round did not run `save_csv()`.
  - This round did not change the return calculation formula.
- This commit is report metadata exposure / credibility guard only.
- This commit is not a real backtest.
- This commit does not approve any source.
- This commit does not unlock any gate.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  implementation gap planning, docs-only return-basis clarification, docs-only
  report metadata traceability planning, or docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, `save_csv()` run, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No `save_csv()` run.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest NAV Basis Metadata Propagation Guard Cutpoint

- 2026-07-09 committed fourth code safety refactor:
  `b561920b914f9312c34b117feef16842b7db1668 fix: propagate backtest NAV basis metadata`.
- Commit `b561920b914f9312c34b117feef16842b7db1668` contains only:
  `core/backtest/engine.py`.
- The code refactor updates `core/backtest/engine.py::run_backtest()` to read
  NAV basis metadata from `data.nav_cache[code].attrs`.
- The metadata propagation includes:
  - `return_basis`.
  - `nav_basis_used`.
  - `research_only`.
  - `production_allowed`.
  - `degraded_reason`.
- The propagated fields are written into `MonthResult.metadata`.
- `MonthResult` adds default-compatible conservative fields.
- The refactor explicitly preserves:
  - `backtest_credibility="blocked"`.
  - `gate_unlock=False`.
  - `source_approval_status="not_approved"`.
  - `production_allowed=False`.
  - `research_only=True`.
- The refactor does not change the return calculation formula.
- This commit is metadata propagation / credibility guard work only.
- This commit is not a real backtest.
- This commit does not approve any source.
- This commit does not unlock any gate.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  metadata propagation traceability, docs-only credibility guard review, or
  docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## BacktestData NAV Return Basis Explicitness Cutpoint

- 2026-07-09 committed minimal code cutpoint:
  `21268ab168e2912ca59004ee1940ef944ddb2913 fix: make BacktestData NAV return basis explicit`.
- Commit `21268ab168e2912ca59004ee1940ef944ddb2913` contains only:
  `core/backtest/data.py`.
- Scope:
  - `BacktestData.load_nav()` no longer silently returns a bare legacy
    `df["nav"]` series as the return input.
  - The function now validates NAV CSV frames with `validate_nav_dataframe()`.
  - It selects the return metric NAV series with
    `select_nav_series(..., usage="return_metric")`.
  - It uses `classify_nav_basis()` to attach explicit basis metadata such as
    `return_basis`, `nav_basis_used`, source column, `research_only`,
    `production_allowed`, and `degraded_reason`.
  - It preserves the public compatibility contract: return type remains
    `pd.Series | None`, `self.nav_cache[code]` still caches the returned
    Series, and failure paths still return `None`.
- Legacy `nav`, `unit_nav`, and `acc_nav` remain research-only /
  non-production basis candidates. They are not treated as approved
  adjusted NAV and do not create production credible return claims.
- This cutpoint is not a real backtest.
- This cutpoint is not a checker, pytest, pipeline, or backtest run.
- This cutpoint is not AkShare approval.
- This cutpoint is not local libraries approval.
- This cutpoint is not adjusted NAV source approval.
- This cutpoint is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest NAV Return Basis Explicitness Cutpoint

- 2026-07-09 committed pure code safety / NAV basis explicitness change:
  `02c84ff758d117bc796a037b0a82e86204f2cb38 fix: make backtest NAV return basis explicit`.
- Commit `02c84ff758d117bc796a037b0a82e86204f2cb38` contains only:
  `scripts/_backtest_common.py`.
- Code safety change:
  - `scripts/_backtest_common.py::load_nav()` no longer silently returns a
    bare `df["nav"]` as the return input.
  - After reading the NAV CSV, `load_nav()` calls `validate_nav_dataframe()`.
  - `load_nav()` uses `select_nav_series(..., usage="return_metric")` to
    choose the return-input NAV series.
  - The return value remains a pandas `Series`.
  - NAV basis metadata is written into `Series.attrs`.
  - Legacy `nav`, `unit_nav`, and `acc_nav` remain marked as
    `research_only=True` and `production_allowed=False`.
  - Legacy `nav`, `unit_nav`, and `acc_nav` are not interpreted as, renamed to,
    or promoted into production-credible `adjusted_nav`.
- This commit is pure code safety / NAV basis explicitness only.
- This commit is not a real backtest.
- This commit does not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.
- This commit does not unlock any gate.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  implementation gap planning, docs-only return-basis clarification, or
  docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Main-Force As-Of Guard Code Safety Cutpoint

- 2026-07-09 committed pure code safety / lookahead guard:
  `3aed3fe191507394fb7076358d216d2efbcee80d fix: add as-of guard to main-force filter`.
- Commit `3aed3fe191507394fb7076358d216d2efbcee80d` contains only:
  `scripts/pipeline.py`.
- The code safety change adds `as_of` clipping support to
  `scripts/pipeline.py::filter_by_main_force()`.
- `as_of=None` keeps the default behavior compatible with the previous path.
- When `as_of` is provided, it is converted to `pd.Timestamp`.
- For NAV indexed by `DatetimeIndex`, or by an index named `date` /
  `trade_date`, the function keeps only records with date `<= as_of`.
- The monthly pipeline path passes `signal_end = month_end(year, month)` into
  `filter_by_main_force(..., as_of=signal_end)`.
- If there is no recognizable date column/index for clipping, the function
  raises `ValueError` rather than silently using a full series.
- Verification:
  - Did not run `py_compile`, because it would write `__pycache__`.
  - Completed read-only `compile(...)` syntax check successfully.
- This commit is pure code safety / lookahead guard work.
- This commit is not a real backtest.
- This commit is not source approval.
- This commit is not adjusted NAV source approval.
- This commit is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording or explicitly
  authorized pure code-safety changes that do not write artifacts, approve
  sources, run real backtests, or unlock gates.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest Return Contract Minimal Remediation Plan Cutpoint

- 2026-07-09 committed docs-only minimal remediation plan:
  `59daec8ae1c5fab11f3908025ae54b88a11c3ca7 docs: add backtest return contract minimal remediation plan`.
- Commit `59daec8ae1c5fab11f3908025ae54b88a11c3ca7` contains only:
  `docs/backtest_return_contract_minimal_remediation_plan.md`.
- The document is a docs-only minimal remediation plan for organizing:
  - code-safe transformations that can be done immediately.
  - items that must wait for source approval.
  - items that are strictly prohibited.
  - the Phase 1-4 remediation order.
  - each remediation item's target files/functions, risk, and blocked status.
  - first cut suggestion:
    `scripts/pipeline.py::filter_by_main_force()` should add `as_of`
    trimming.
- The document is not a code change.
- The document is not a real backtest.
- The document is not source approval.
- The document is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  remediation planning, docs-only traceability refinement, or future code-safe
  remediation only where it does not require source approval or credibility
  claims.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest Return Calculation Contract Cutpoint

- 2026-07-09 committed docs-only backtest return calculation contract:
  `6cd25d5484413eff9030a705f1dc827fc52bb501 docs: add backtest return calculation contract`.
- Commit `6cd25d5484413eff9030a705f1dc827fc52bb501` contains only:
  `docs/backtest_return_calculation_contract.md`.
- The contract document is docs-only. It defines the return-calculation
  contract for:
  - `daily_return`.
  - `cumulative_return`.
  - `strategy_return`.
  - `benchmark_return`.
  - DCA / cash-flow / XIRR / money-weighted return boundaries.
  - NAV field rules and adjusted NAV source credibility boundary.
  - signal, decision, execution, NAV, FX, publication, and available-date
    timing semantics.
  - no-lookahead invariants.
  - QDII / cross-market / FX / T+1 / publication-delay requirements.
  - output metric traceability fields.
  - future artifact manifest / checksum / source identity coverage.
  - risk classification and docs-only next TODO.
- The contract separates mechanically valid return formulas from credible real
  backtest return claims. Formula safety does not clear source, NAV-basis,
  timing, checksum, or gate blockers.
- The contract is not credible adjusted NAV source approval.
- The contract is not AkShare approval.
- The contract is not local libraries approval.
- The contract is not a real backtest result.
- The contract is not an artifact manifest update.
- The contract is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed by the commit.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  cutpoint does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability refinement, docs-only return-basis clarification, or docs-only
  source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## AkShare Offline Evidence Review Checklist Cutpoint

- 2026-07-09 committed docs-only offline evidence review checklist:
  `90c9bcb docs: add offline AkShare evidence review checklist`.
- Commit `90c9bcb` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/offline_evidence_review_checklist.md`.
- The checklist is docs-only. It only defines how a future human review should
  evaluate offline evidence submitted for the AkShare / Tiantian / Eastmoney
  adjusted NAV candidate route.
- The checklist explicitly distinguishes:
  - evidence received.
  - evidence complete.
  - source approval review eligible.
  - source approved.
- The checklist does not collect evidence, verify evidence, approve a source,
  approve local libraries, approve adjusted NAV, or unlock any gate.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  round must not process, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning or evidence review.
- Do not proceed directly to data fetch, probe, backfill, or real backtest.
- If the route advances later, first complete the offline evidence itself or
  add prerequisite review rules for a future source approval review.
- Until evidence reaches the source approval standard, do not approve AkShare,
  local libraries, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## AkShare Evidence Packet Index Cutpoint

- Last updated: 2026-07-09.
- 2026-07-09 committed docs-only evidence packet index:
  `09182cc docs: add AkShare evidence packet index`.
- Commit `09182cc` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md`.
- `packet_index.md` is a docs-only evidence packet index/status matrix.
- It only indexes existing packet files, commit map, workflow order, current
  status matrix, non-approval boundary, and forbidden next actions.
- It is not evidence review.
- It is not source approval.
- It is not gate unlock.
- It does not prove an adjusted NAV source credible.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current intake and decision state

- `evidence_received: no`.
- `evidence_complete: no`.
- `source_approval_review_eligible: no`.
- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning or evidence review.
- Do not treat the packet index as submitted evidence, evidence completeness,
  source approval review eligibility, source approval, or gate unlock.
- Do not approve any source until evidence is complete, the source approval
  rubric has passed, and a separate independent decision record explicitly
  approves the source within a stated scope.
- Source approval, if it ever occurs, still does not automatically generate
  NAV, run a backtest, create allowlists, create manifests, or unlock any gate.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## AkShare Offline Evidence Intake Packet Template Cutpoint

- Last updated: 2026-07-09.
- 2026-07-09 committed docs-only offline evidence intake packet template:
  `eadf2c8 docs: add offline AkShare evidence intake packet template`.
- Commit `eadf2c8` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/offline_evidence_intake_packet_template.md`.
- The file is a docs-only offline evidence intake packet template.
- Its only purpose is to support future registration of human-submitted
  offline evidence material inventories and intake status for the AkShare /
  Tiantian / Eastmoney / local-library route.
- It is not evidence review.
- It is not source approval.
- It is not gate unlock.
- It does not prove an adjusted NAV source credible.
- Future progress still requires the separate
  `offline_evidence_review_checklist.md`, `source_approval_review_rubric.md`,
  and an independent source approval decision record.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current intake and decision state

- `evidence_received: no`.
- `evidence_complete: no`.
- `source_approval_review_eligible: no`.
- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning or evidence review.
- If the route advances, first wait for or organize actual offline evidence.
  The intake template must not be used as a substitute for evidence.
- Do not approve any source until evidence is complete, the source approval
  rubric has passed, and a separate independent decision record explicitly
  approves the source within a stated scope.
- Source approval, if it ever occurs, still does not automatically generate
  NAV, run a backtest, create allowlists, create manifests, or unlock any gate.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## AkShare Source Approval Decision Template Cutpoint

- 2026-07-09 committed docs-only source approval decision record template:
  `9426f0b docs: add AkShare source approval decision record template`.
- Commit `9426f0b` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/source_approval_decision_record_template.md`.
- The template is docs-only. It is only a template for a future source approval
  decision record.
- The template is not the current approval record.
- The template default state is no decision / no approval / blocked.
- The template does not approve AkShare, approve local libraries, approve any
  adjusted NAV source, prove real backtest credibility, or unlock any gate.
- Even if a future source approval decision approves a candidate source, that
  approval cannot automatically run a backtest, generate NAV, create CSV files,
  create manifests, create allowlists, create pilot NAV files, update memory,
  write `data/**` or `results/**`, or unlock any gate.
- Any future source approval still requires separate gate review, separate
  memory update, and explicit authorization for any data, validation, checker,
  pipeline, or backtest action.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning or evidence review.
- If the route advances, first wait for or organize the offline evidence itself.
  The decision template must not be used as a substitute for evidence.
- Do not approve any source until evidence is complete, the source approval
  rubric has passed, and a separate independent decision record explicitly
  approves the source within a stated scope.
- Source approval, if it ever occurs, still does not automatically generate
  NAV, run a backtest, create allowlists, create manifests, or unlock any gate.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.
- Do not treat `acc_nav`, cumulative NAV, unit NAV, or legacy `nav` as
  `adjusted_nav`.

### Unrelated state

- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and must stay out of this commit.

## AkShare Offline Evidence Request Template Cutpoint

- 2026-07-09 committed docs-only offline evidence request template:
  `cc9d4ab docs: add offline AkShare evidence request template`.
- Commit `cc9d4ab` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/offline_evidence_request_template.md`.
- The offline evidence request template is docs-only. It only requests offline
  evidence for the AkShare / Tiantian / Eastmoney adjusted NAV candidate route.
  It does not collect evidence, verify evidence, approve evidence, approve a
  source, or unlock any gate.
- The AkShare evidence packet now has:
  - skeleton.
  - route feasibility review.
  - offline evidence request template.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  round did not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning or evidence review.
- Do not proceed directly to data fetch, probe, backfill, or real backtest.
- If the route advances later, first complete the offline evidence packet items:
  source identity, endpoint/file identity, field semantics, license/terms,
  retrieval method, source version/publication date, adjusted NAV semantics,
  dividend/reinvestment treatment, split/share-class treatment, FX/currency
  basis, QDII timing, frozen-universe coverage, sample/checksum, and read-only
  validation design.
- Until evidence reaches the source approval standard, do not approve AkShare,
  local libraries, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## AkShare Source Approval Review Rubric Cutpoint

- 2026-07-09 committed docs-only source approval review rubric:
  `2b2406f docs: add AkShare source approval review rubric`.
- Commit `2b2406f` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/source_approval_review_rubric.md`.
- The rubric is docs-only. It defines future source approval review standards
  for the AkShare / Tiantian / Eastmoney adjusted NAV candidate route.
- The rubric is not an approval record and cannot automatically approve any
  source.
- Any approval decision must be made in a separate independent decision record.
- The rubric covers scope, prerequisites, minimum approval evidence, mandatory
  rejection criteria, adjusted NAV semantics, dividend/reinvestment,
  QDII timing, frozen-universe coverage, license/terms, read-only
  reproducibility, sample/checksum manual review, and the AkShare/local-library
  boundary.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning, evidence review, or
  approval-decision template planning.
- Do not proceed directly to data fetch, probe, backfill, or real backtest.
- If the route advances later, first prepare a source approval decision record
  template; the template itself must not approve any source.
- Until evidence reaches the rubric standard and a separate approval decision
  exists, do not approve AkShare, local libraries, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest System Traceability And No-Lookahead Review Cutpoint

- 2026-07-09 committed docs-only backtest system traceability and
  no-lookahead review:
  `f971099a8a73276765a31b292d4015bc7e964fee docs: add backtest traceability and no-lookahead review`.
- Commit `f971099a8a73276765a31b292d4015bc7e964fee` contains only:
  `docs/backtest_system_traceability_and_no_lookahead_review.md`.
- The review document is docs-only. It decomposes current backtest system
  credibility into reviewable checklists for:
  - backtest entry chains.
  - return calculation basis.
  - NAV basis.
  - DCA / XIRR / cash-flow boundaries.
  - no-lookahead risks.
  - output metric traceability.
  - future artifact manifest / checksum / source identity requirements.
  - risk matrix.
  - docs-only next TODO.
- The review turns return accuracy and no-lookahead concerns into a static
  audit checklist. It does not run or validate a real backtest.
- The review is not credible adjusted NAV source approval.
- The review is not AkShare approval.
- The review is not local libraries approval.
- The review is not a real backtest result.
- The review is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability checklist refinement, or docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, or any adjusted
  NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest Return Contract Implementation Gap Review Cutpoint

- 2026-07-09 committed docs-only backtest return contract implementation gap
  review:
  `17f3107bf21c08fd5ff9d891edc910bec5e8bd01 docs: add backtest return contract implementation gap review`.
- Commit `17f3107bf21c08fd5ff9d891edc910bec5e8bd01` contains only:
  `docs/backtest_return_contract_implementation_gap_review.md`.
- The review document is docs-only. It compares the current implementation
  against the return calculation contract across:
  - current code chains.
  - return-rate implementation.
  - NAV basis.
  - no-lookahead risks.
  - traceability gaps.
  - risk matrix.
  - minimum future implementation tasks.
- The review is an implementation gap review only. It is not a code change.
- The review is not a real backtest.
- The review is not credible adjusted NAV source approval.
- The review is not AkShare approval.
- The review is not local libraries approval.
- The review is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  implementation gap planning, docs-only return-basis clarification, or
  docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Pipeline Backtest Output Credibility Guard Cutpoint

- 2026-07-09 committed pipeline output credibility guard:
  `ab8dcde497f660d57155fd46ca7f75fd041ef06d fix: mark pipeline backtest outputs as blocked`.
- Commit `ab8dcde497f660d57155fd46ca7f75fd041ef06d` contains only:
  `scripts/pipeline.py`.
- The commit is a pipeline output credibility guard only. It is not a real
  backtest, not source approval, and not a gate unlock.
- The commit adds `BACKTEST_METADATA` with:
  - `backtest_credibility="blocked"`.
  - `source_approval_status="not_approved"`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- `run_pipeline_backtest()` now adds those five metadata fields to every
  future results DataFrame row.
- `print_report()` now prints `BACKTEST_CREDIBILITY_BLOCKED` and the
  not-approved / no-gate state:
  - `source_approval_status=not_approved`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- The commit does not change return-rate, win-rate, cumulative-return,
  monthly-return, or metric calculation formulas.
- The commit did not run `scripts/pipeline.py`.
- The commit did not write `results/**`.
- This memory update does not run pipeline, checker, pytest, API calls, data
  fetch, probe, backfill, import validation, or any real backtest.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability clarification, or another narrowly scoped output credibility
  guard that does not claim real backtest credibility.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Unified Backtest Output Credibility Guard Cutpoint

- 2026-07-09 committed unified backtest output credibility guard:
  `e94b762476cae30deddce39b1d0f182ef4c19d40 fix: mark unified backtest outputs as blocked`.
- Commit `e94b762476cae30deddce39b1d0f182ef4c19d40` contains only:
  `scripts/unified_backtest.py`.
- The commit is a unified backtest output credibility guard only. It is not a
  real backtest, not source approval, and not a gate unlock.
- The commit adds `BACKTEST_METADATA`.
- `run_unified_backtest()` will add these five metadata fields to every future
  results DataFrame row:
  - `backtest_credibility="blocked"`.
  - `source_approval_status="not_approved"`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- `print_report()` console output now explicitly shows the blocked /
  not-approved / no-gate state:
  - `backtest_credibility=blocked`.
  - `source_approval_status=not_approved`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- The commit does not change return-rate, win-rate, cumulative-return,
  monthly-return, or metric calculation formulas.
- The commit did not run `scripts/unified_backtest.py`.
- The commit did not write `results/**`.
- This memory update does not run unified backtest, checker, pytest, pipeline,
  API calls, data fetch, probe, backfill, import validation, or any real
  backtest.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability clarification, or another narrowly scoped output credibility
  guard that does not claim real backtest credibility.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Selection Backtest Output Credibility Guard Cutpoint

- 2026-07-09 committed eleventh cutpoint selection backtest output
  credibility guard:
  `fa6746e41c8007fc99e27b47bfa2cf11d85c7367 fix: mark selection backtest outputs as blocked`.
- Commit `fa6746e41c8007fc99e27b47bfa2cf11d85c7367` contains only:
  `scripts/selection_backtest.py`.
- The commit is a selection backtest output credibility guard only. It is not
  a real backtest, not source approval, and not a gate unlock.
- The commit adds `BACKTEST_METADATA`.
- `selection_backtest.csv` output rows corresponding to `bt` will add these
  five metadata fields in future runs:
  - `backtest_credibility="blocked"`.
  - `source_approval_status="not_approved"`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- `random_baseline.csv` output rows corresponding to `random_df` will add the
  same five metadata fields in future runs.
- `print_report()` console output now explicitly shows
  `BACKTEST_CREDIBILITY_BLOCKED` and the not-approved / no-gate state:
  - `source_approval_status=not_approved`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- The commit does not change cumulative return, monthly win rate, random
  baseline, conclusion judgment, or any calculation formula.
- The commit did not run `scripts/selection_backtest.py`.
- The commit did not write `results/**`.
- This memory update does not run selection backtest, checker, pytest,
  pipeline, API calls, data fetch, probe, backfill, import validation, or any
  real backtest.
- This memory update does not create CSV, manifest, allowlist, or pilot NAV
  artifacts.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability clarification, or another narrowly scoped output credibility
  guard that does not claim real backtest credibility.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No API call.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Trading Engine Output Credibility Guard Cutpoint

- 2026-07-09 committed twelfth cutpoint trading engine output credibility
  guard:
  `38ba7de3b5946719976a0b0e70a227b7fe22d956 fix: mark trading engine outputs as blocked`.
- Commit `38ba7de3b5946719976a0b0e70a227b7fe22d956` contains only:
  `core/trading/engine.py`.
- The commit is a trading engine output credibility guard only. It is not a
  real backtest, not source approval, and not a gate unlock.
- `print_summary()` console output now explicitly shows
  `BACKTEST_CREDIBILITY_BLOCKED` and the not-approved / no-gate state:
  - `source_approval_status=not_approved`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- `save_csv()` future `daily_nav.csv` and `trades.csv` rows will add these
  five metadata fields:
  - `backtest_credibility="blocked"`.
  - `source_approval_status="not_approved"`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- The commit did not run `save_csv()`.
- The commit does not change cumulative return, Sharpe, win rate, max
  drawdown, or any metric formula.
- This memory update does not run trading engine, real backtest, checker,
  pytest, pipeline, API calls, data fetch, probe, backfill, import validation,
  or any real backtest.
- This memory update does not create CSV, manifest, allowlist, or pilot NAV
  artifacts.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability clarification, or another narrowly scoped output credibility
  guard that does not claim real backtest credibility.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No API call.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## v1.0 Strategy Release Cutpoint (2026-11-30)

- **confirmed (research-only v1.0 release):** 按用户决定完成 Phase 2
  v1.0 策略调仓脚本定型。2019–2026 八个自然年的研究结论用于淘汰
  E1/E2/E3，并锁定 B2：27 只行业 ETF 等权合计 60%，`511010`
  占 40%，按月再平衡。该覆盖由 2019–2022 一次性投入研究与
  2023–2026 逐日定投研究组成，不是同口径连续八年回测；2019–2022
  未测试 E3。Laya V2 独立定位为人工研报情报工具，其输出不得作为
  策略交易开关。
- **confirmed (implementation):** 新增
  `scripts/run_b2_rebalance_v1.py` 与
  `scripts/laya_daily_digest.py`。B2 脚本仅生成
  `reports/v1_release/rebalance_plan_latest.{md,json}` 的
  `paper_only` 模拟清单；Laya 脚本仅从预测 JSONL 生成人工日报。
  两者均不写入 `positions.db`，不改变 Gate、冻结权重或历史行情数据。
