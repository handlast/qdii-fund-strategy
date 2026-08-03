# Personal Daily Strategy Stage 3 Implementation And Test Design 03a

## 0. 执行单元和语义来源

- `execution_unit`: `personal_daily_strategy_stage3_design_03a`
- 本文性质：阶段 3 实施与测试设计，仅用于后续代码单元；本文不实现代码、不创建测试 fixture、不写数据或账本。
- 冻结合同：`docs/personal_daily_strategy_contract_frozen_candidate_02d.md`
- 合同 SHA-256：`3670a10268075ad128245c39aee2ac3913474936c4eafc6abf00867826254ae3`
- 合同正文中的 candidate 标签保持原样。本设计只把合同正文作为业务语义来源；合同当前验收状态取 `docs/project_memory.md` 的 `Current Snapshot`，不从 candidate 标签重新推导。
- 当前有效状态（以 Current Snapshot 为准）：`contract_frozen=true`、`accepted=true`、`contract_ready=true`、`code_ready=false`、`nonzero_daily_amount_allowed=false`。`PENDING_STAGE_4_EVIDENCE` 和 `IMPLEMENTATION_GAP` 仍是独立阻断项。
- 固定执行范围：只允许 `012922` 和 `021842`。`acc_nav_research_only` 只能作为研究说明，不能作为执行 NAV、账本 NAV 或 `adjusted_nav`。

本设计不改变合同、`project_memory`、Gate、部署配置或任何生产状态。后续实现必须在本设计和冻结合同之间发生冲突时停止并回报，不得自行扩展合同语义。

## 1. 检查边界和工作区基线

开始前已完成以下只读检查：

1. 阅读根目录 `AGENTS.md`、`docs/project_memory.md` 的 `Current Snapshot` 和冻结合同。
2. 使用 `Get-FileHash -Algorithm SHA256` 校验冻结合同，结果与上方哈希一致。
3. 记录 `git status --short --untracked-files=all`。基线输出为 232 条：23 条已有 tracked 修改，209 条未跟踪项。工作区包含大量用户改动和生成产物；本执行单元不整理、不暂存、不覆盖、不回退这些内容。
4. 只对当前源文件做静态阅读；没有联网、抓取渠道证据、运行日策略、回测、寻优、因子挖掘或数据更新。

本执行单元唯一新增文件应为本文。未来实现和测试文件只在下文作为设计边界列出，当前不创建。

## 2. 当前调用链

### 2.1 单基金 wrapper 链路

当前两个 wrapper 的共同结构是：

```text
run_yfd_012922.bat / run_guofu_021842.bat
  -> strategies/daily_strategy.py main()
       -> fetch_fund_nav_from_akshare()
       -> fetch_market_data()
       -> fetch_fund_purchase_status_from_csv() 或 fetch_fund_purchase_status()
       -> apply_purchase_limit_override()
       -> add_market_indicators()
       -> 可选 run_parameter_optimization()
       -> prepare_scored_for_config()
       -> run_backtest()
       -> save_outputs()
       -> results/*_today_buy_amount.csv 等
  -> strategies/position_tracker.py record-dca
       -> strategies.ledger.record_dca_from_csv()
       -> strategies.ledger.record_trade()
       -> core.db.insert_trade()
```

证据：

- `run_yfd_012922.bat` 和 `run_guofu_021842.bat` 在策略成功后都无条件继续执行 `position_tracker.py record-dca`。
- `strategies/daily_strategy.py:1843-1928` 组装配置、抓取 NAV/市场/申购状态，并在接口失败时把 `purchase_status` 设为 `None`。
- `strategies/daily_strategy.py:1931-2004` 可运行寻优、评分、回测并调用 `save_outputs`。
- `strategies/daily_strategy.py:1328-1657` 写入 summary、daily backtest、daily suggestion、risk alerts、latest recommendation 和 today buy amount 文件；其中没有合同门禁字段，也没有用户确认事件。
- `strategies/position_tracker.py:142-177` 暴露 `record-dca` 子命令；`strategies/ledger.py:146-216` 从最新 CSV 读取 `buy_amount`、`nav` 和 `execution_score`，再调用 `record_trade`。
- `core/db.py:15-29` 的 `trades` 表是实际交易账本；`core/db.py:262-285` 的 `insert_trade` 直接插入交易记录。

因此，`daily_strategy.py` 本身虽然没有直接导入 `strategies.ledger`，但 wrapper 把“重新计算成功”与“真实买入已发生”错误地串成了同一条时序。

### 2.2 `scripts/daily_pipeline.py` 链路

```text
scripts/daily_pipeline.py
  -> daily_fetch.py
  -> _run_daily_signals()
       -> strategies/daily_strategy.py --fund <target>
       -> strategies/position_tracker.py snapshot
            -> strategies.snapshot.snapshot_from_csv()
            -> core.db.record_daily_snapshot()/record_daily_factors()
       -> portfolio.py（全部目标成功时）
```

证据：

- `scripts/daily_pipeline.py:227-248` 没有显式基金参数时，会从持仓 CSV、DB 和 ledger CSV 推导 active fund；这不是固定范围白名单。
- `scripts/daily_pipeline.py:270-286` 只生成 `daily_strategy.py` 命令，当前没有合同状态、严格方案 A 输入或用户确认输入。
- `scripts/daily_pipeline.py:304-340` 成功后调用 `position_tracker.py snapshot`，并可能调用 `portfolio.py`。
- `strategies/snapshot.py:72-207` 写 daily snapshot/factor 诊断状态，但不写 `trades`；这些写入不能被当成用户买入或现金权威。

### 2.3 汇总和 API 链路

- `portfolio.py:44-108` 直接读取 `buy_amount`/`primary_buy_amount`，把正数汇总成组合买入金额；没有读取 `eligible` 或 `nonzero_daily_amount_allowed`。
- `api/server.py:668-779` 从 `today_buy_amount.csv` 或 `latest_recommendation.csv` 读取金额；缺少新文件时还会回退到旧 recommendation。
- `api/server.py:3766-3829` 在存在正数 `buy_amount` 时返回 `signal="execute"`；它没有验证合同字段。
- `api/server.py:360-561` 将持仓基金和配置基金合并为 actionable targets，持仓来源可包含合同固定范围以外的基金。

后续实现若只修 `daily_strategy.py` 而不封住这些 downstream 读取路径，旧 CSV 仍可能被展示为可执行，不能满足当前非零建议关闭要求。

## 3. 已知实现缺口及证据位置

下表描述的是当前工作区实际代码，不把合同文字误认为已经实现。

| 编号 | 当前证据 | 与冻结合同的冲突 | 后续设计约束 |
| --- | --- | --- | --- |
| G-01 | `core/utils.py:101-104` 的 `clean_score` 把 NaN/无穷替换为 50；`core/scoring.py:433-440` 对缺失评分补 50；`daily_strategy.py:389-391, 656, 1465-1468` 对执行评分补 50 | PDS-02A-09 要求执行关键缺失拒绝，不能把诊断回退值进入执行路径 | 评分只能进入 `diagnostic`，缺失值保留缺失原因；不得把 50 复制到执行金额或门禁输入 |
| G-02 | `daily_strategy.py:166-231` 的 `pause_dynamic_amounts` 依据评分、阈值和防微笑决定金额和暂停；`prepare_scored_for_config` 在 `:894-905` 预先生成暂停金额 | PDS-02A-11 的 11-A 明确停用自动评分暂停；评分、防追高、防微笑、K 线、政策信号不能影响金额、`eligible` 或 `not_paused` | 保留只读诊断列可以，但合同金额和 `not_paused` 必须绕开这些函数输出 |
| G-03 | `core/scoring.py:542-552` 在 `purchase_status` 缺失时返回“按模型金额执行”；`daily_strategy.py:1922-1924` 的接口异常路径正会产生 `None` | 未知申购状态不能等于开放 | 合同适配器把 `None`、空串、未知枚举、异常返回统一设为 `purchase_open=false` |
| G-04 | `core/scoring.py:554-585` 只识别包含“暂停/关闭/不可”的状态，其他未知文本可继续；`daily_strategy.py:477-479` 的历史约束也只识别这些关键词 | 未知状态、暂停、关闭都必须归零；不能依赖包含词的宽松解析 | 使用显式 canonical 状态和证据有效期；未知和未枚举状态拒绝 |
| G-05 | `core/scoring.py:562-580` 允许缺失限额/起购额/费率；`apply_purchase_limit_override` 在 `:501-531` 可补默认限额和“未知”状态 | 未知限额、费用不能变成无限额、零费或可执行 | 限额、起购额、费率必须有有限数值和适用证据；无证据的 wrapper override 只能是诊断/观察值 |
| G-06 | `core/config.py:239-256` 的 `fee_rate=0.0`、`cash_budget` 是运行参数；`run_strategy` 在 `daily_strategy.py:688-703` 以单次回测预算消耗金额 | 合同要求用户确认总资金池、现金 authority、as-of 和确认时间；不能用运行参数代表用户资金 | 建立独立的 budget/cash 输入 schema；历史回测预算不得进入 `budget_confirmed` 或 `cash_fresh_and_sufficient` |
| G-07 | `daily_strategy.py:685-703` 可从模型金额和 `cash_budget` 截断金额；没有自然日期限、余额变更或剩余分配事件 | 缺少总资金池、期限和现金门禁 | 预算和期限门禁纯函数化；缺失、过期、一致性错误全部 false |
| G-08 | `daily_strategy.py:94-155` 生成 demo 数据；`core/data_fetcher.py:119-180` 返回单位 NAV，同时可带 `acc_nav` 与 `return_basis`；输出没有合同 `净值口径`/`visible_datetime` | `acc_nav_research_only` 不能作为执行口径；严格方案 A 需要来源日历和 visible 时间 | 执行输入必须携带明确 `nav_basis`；`acc_nav` 只写研究字段，不能传给金额或账本 |
| G-09 | `core/config.py:94-99` 和 CLI `daily_strategy.py:1676-1682, 1787-1821` 使用固定 lag；`fetch_market_data`/`add_market_indicators` 没有合同来源日历、expected update 或 visible 链 | 严格方案 A 不接受代码观察 lag 推断最大年龄 | `data_fresh_and_visible` 必须逐类别读取证据包；没有证据即 false |
| G-10 | `daily_strategy.py:1504-1533` 只把当前 `purchase_status` 的简单字段写入 CSV，没有渠道身份、effective/available/expiry、checksum、截止/确认/结算语义 | `channel_rules_valid`、`purchase_open`、`fee_known`、`limits_known` 无法由现有列证明 | 新输出 schema 必须保留规则证据链；旧 CSV 不能回填缺失字段 |
| G-11 | `run_yfd_012922.bat`、`run_guofu_021842.bat` 策略成功后自动 `record-dca`；`record_dca_from_csv` 在 `:179-213` 只检查 `buy_amount>0`，不检查用户确认、确认时间或手工成功 | 违反 `ledger_write_allowed` 完整公式和重新计算/已买入分离 | 删除自动后续记账；真实写账只能由显式确认事件进入 |
| G-12 | `record_dca_from_csv` `:181-212` 使用 CSV 的模型金额和 NAV，并固定 `fee=0.0`；`nav<=0` 时 shares 归零但仍未建立合同门禁 | 不能用模型金额、历史结果或零费代替确认金额、已知费用和有效 NAV | 新写账 API 只接收确认事件和已验证候选；无有限正金额、确认时间或成功声明不写 |
| G-13 | `core/db.py:15-29, 262-285` 的交易表没有 confirmation event、确认时间、渠道、NAV 口径或证据引用字段 | 合同要求真实账本保留确认金额、确认时间、渠道、NAV 口径和证据标识 | 后续仅为新确认交易增加必要结构化元数据；历史行不得反向提升为已确认事件 |
| G-14 | `daily_strategy.py:1660-1839` 默认允许 `017641`，`core/config.py:85-89` 还有 `017641` override；`daily_pipeline.py:227-248` 和 API held target 也可推导其他代码 | 合同固定范围仅 `012922`、`021842` | 入口统一 allowlist；超范围返回 blocked/zero，不从持仓观察值扩展范围 |
| G-15 | `portfolio.py:50-85`、`api/server.py:727-779` 读取 raw amount；`api/server.py:3791-3806` 依据金额返回 `execute` | 旧输出可能在合同状态不完整时产生正数并传播为可执行 | downstream 只消费合同 row；`eligible=false`、stage blocker 或字段缺失时只能展示 0/不可用，不能从旧字段回退 |
| G-16 | 现有测试 `tests/test_daily_strategy_math.py:65-72` 明确断言 `purchase_status=None` 使用模型金额；`tests/test_daily_strategy_resonance.py:30-42` 明确断言缺失共振评分补 50；`tests/test_daily_strategy_pause.py:23-72` 断言评分改变暂停和金额 | 这些是旧/诊断语义，不能作为合同门禁验收 | 保留 legacy diagnostic 测试需与 contract path 隔离；新增合同 fixture 测试验证其不会改变最终金额/门禁 |

## 4. 最小未来文件改动边界

这里只给出后续实现单元的边界，当前不改这些文件。

### 4.1 必须改动或新增的边界

| 文件 | 后续唯一责任 | 明确禁止 |
| --- | --- | --- |
| `strategies/personal_daily_contract.py`（建议新增一个纯模块） | 定义最小字段 schema、有限数/时间/allowlist 校验、严格证据状态、`evaluate_eligible`、`evaluate_ledger_write_allowed` 和 fail-closed 输出；只接收结构化输入，不读 CSV/DB、不调用网络、不导入评分模块 | 不放策略评分、回测、文件写入、默认值、自动下单逻辑 |
| `strategies/daily_strategy.py` | 保留现有 NAV/市场/评分计算作为诊断来源；在最终输出前转换为合同 row；重新计算入口只能调用 contract evaluator 和输出诊断/建议文件，不调用 ledger 写入 | 不让 `score_to_amount`、`pause_dynamic_amounts`、`purchase_execution_status` 直接决定合同金额、`eligible` 或 `not_paused` |
| `strategies/ledger.py` | 将真实写入收口为显式 confirmed-buy 事件；验证 `ledger_write_allowed` 后使用用户实际确认金额和确认时间写入；保留幂等 event id | 不从 `today_buy_amount.csv` 猜测确认，不从历史 ledger 猜测现金，不使用 model amount 或默认 fee |
| `strategies/position_tracker.py` | DCA CLI 只能接收显式基金/日期/确认金额/确认时间/成功声明/事件引用；旧 `record-dca` 自动语义必须移除、阻断或改成显式确认入口 | 不让 `--record-dca` 在没有用户事件时写账；T-trading 路径不得成为本合同入口 |
| `core/db.py` | 为新交易事件保存确认时间、event id、渠道、NAV basis、证据引用和用户成功声明等必要结构化元数据，并提供向后兼容迁移；旧行元数据为空即不可用于授权 | 不把旧 CSV/SQLite 行补成用户确认事件 |
| `run_yfd_012922.bat`、`run_guofu_021842.bat` | 只启动重新计算/诊断；去除策略成功后的自动 `record-dca` | 不增加自动确认或自动下单替代品 |
| `scripts/daily_pipeline.py` | 只调度固定两只基金；保持 snapshot/factor 为诊断写入并明确不触碰 `trades`；不从 arbitrary active holdings 扩展范围 | 不把 position snapshot 当成买入确认，不调用自动记账 |

### 4.2 需要同步封口的下游边界

| 文件 | 设计处理 |
| --- | --- |
| `portfolio.py` | 读取新合同 row 的 `建议买入金额_元`、`eligible`、`阻断原因`、`数据状态`；没有完整合同 row 时不回退到旧 raw amount。当前状态下合计必须为 0。 |
| `api/server.py` | actionable target 限定为两个固定代码；读取合同字段而不是推断旧 CSV；缺字段/阻断状态返回 unavailable 或 zero，不返回 `execute`。旁路 A 股、GP/GA、K 线和政策数据继续只做 context。 |
| `core/scoring.py`、`core/utils.py` | 不承担合同门禁。旧评分函数可继续用于 diagnostic/backtest，但 contract path 不得消费其 fallback 后的值；若为避免误用而调整 helper，必须保留诊断与合同边界测试。 |
| `core/config.py`、`config/strategy_weights.yaml` | 不把现有 wrapper 数值升级为用户决定；固定范围检查放在 contract/pipeline 入口。无关回测配置不在本单元重构。 |
| `docs/personal_daily_strategy_contract_frozen_candidate_02d.md`、`docs/project_memory.md`、Gate/部署文件 | 本阶段和后续实现单元均不修改，除非另有独立授权。 |

上述边界是最小闭环：纯 gate 模块避免把合同语义继续埋在回测函数中；wrapper、ledger、pipeline 和下游显示面同时封口，才能保证“重新计算”和“已买入”在实际调用链上真正分离。

## 5. 输入和输出 schema

### 5.1 重新计算输入 `DailyRecomputeInput`

每个固定基金、每次用户点击“重新计算”形成一份只读输入。字段缺失不使用观察默认值。

```text
DailyRecomputeInput {
  runtime_state: {
    contract_ready: bool,
    code_ready: bool,
    nonzero_daily_amount_allowed: bool,
    contract_id: str,
    contract_version: str,
    contract_sha256: str
  },
  fund: {
    fund_code: str,
    fund_name: str
  },
  decision: {
    decision_datetime: timezone-aware datetime,  # Asia/Shanghai
    decision_cutoff_datetime: timezone-aware datetime,
    trigger: "recompute"
  },
  budget: {
    change_amount: finite decimal or null,
    balance: finite decimal or null,
    balance_as_of_datetime: datetime or null,
    user_confirmed_at: datetime or null,
    allocation_duration_calendar_days: positive integer or null,
    allocation_start_datetime: datetime or null,
    remaining_allocation_balance: finite decimal or null
  },
  cash: {
    confirmed_flow_amount: finite decimal or null,
    flow_as_of_datetime: datetime or null,
    flow_confirmed_at: datetime or null,
    available_cash: finite decimal or null,
    authority: non-empty source identity or null,
    as_of_datetime: datetime or null,
    human_confirmed_at: datetime or null
  },
  nav: {
    nav_date: date or null,
    visible_datetime: datetime or null,
    nav_value: finite positive decimal or null,
    nav_basis: "unit_nav" or explicitly evidenced execution basis,
    acc_nav_research_only: finite decimal or null,
    source_identity: str or null,
    source_checksum_or_reference: str or null
  },
  strict_data_evidence: {
    nav, purchase_status, channel_rule, cn_market, overseas_market,
    fx, macro, corporate_action: EvidenceRecord
  },
  channel: ChannelRule,
  purchase: PurchaseState,
  corporate_action: CorporateActionSemantics,
  non_scoring_pause: NonScoringPauseState,
  diagnostics: DiagnosticInputs
}
```

`EvidenceRecord` 至少需要 source identity、effective/available/expiry 或来源声明的周期、visible datetime、时区、修订语义和 checksum/reference。严格方案 A 未取得这些证据时，记录缺失而不是填入代码默认 lag。

`DiagnosticInputs` 可包含 score、执行评分、K 线、动量、波动率、政策、A 股旁路、QDII 溢价等，但它们必须有独立的 diagnostic 标记和来源/时间；它们不属于 `eligible` 输入。当前合同没有冻结一个允许评分推导的金额公式，因此不能从 `DiagnosticInputs` 生成合同执行金额。

### 5.2 用户确认事件 `ConfirmedBuyEvent`

该事件只在用户实际手工下单成功后产生，不能由重新计算或查看结果自动生成。

```text
ConfirmedBuyEvent {
  event_id: non-empty id,
  fund_code: "012922" or "021842",
  decision_date: date,
  confirmation_status: "已确认",
  confirmed_amount: finite number > 0,
  confirmed_at: timezone-aware datetime,
  user_declared_manual_order_success: true,
  channel: exact candidate channel,
  nav_basis: verified execution basis,
  candidate_id_or_checksum: exact recompute candidate reference,
  evidence_reference: non-empty reference
}
```

`用户确认状态` 为 `未确认`、`拒绝`、`过期`、未知或字段缺失时，事件不是可写事件。`confirmed_amount` 不得从模型金额、历史结果、旧 CSV 或 wrapper 参数复制；确认时间不得用运行时间隐式填充。

### 5.3 输出 `DailyRecommendationRow`

每只固定基金每次重新计算输出一行，下面字段必须保留。空值必须同时写入 `数据缺失字段` 或对应 `阻断原因`。

| 字段组 | 字段 | 类型/规则 | 所属责任和缺失处理 |
| --- | --- | --- | --- |
| 核心状态 | `日期` | `Asia/Shanghai` 日期 | 解析失败阻断 |
| 核心状态 | `基金代码` | 仅 `012922`/`021842` | 超范围拒绝，不创建可执行行 |
| 核心状态 | `基金名称` | 身份显示字段 | 缺失标记；不能用观察基金替代身份 |
| 核心状态 | `建议买入金额_元` | 有限、非负；当前必须为 0 | 只来自合同 gate 后的合同 allocator；不得来自 score/model |
| 核心状态 | `允许人工执行` | `是`/`否` | `eligible=false` 或当前 kill switch 为 false 时为“否” |
| 核心状态 | `eligible` | 公式布尔值 | 只由第 6 节原样公式得到；未知 gate 等于 false |
| 核心状态 | `ledger_write_allowed` | 公式布尔值 | 重新计算行必为 false；只由确认事件重新计算 |
| 核心状态 | `用户确认状态` | 未确认/已确认/拒绝/过期 | 重新计算默认“未确认”，不伪造事件 |
| 核心状态 | `人工确认买入金额_元` | 有限数或空 | 未确认时必须空；确认时只用事件金额 |
| 核心状态 | `确认时间` | datetime 或空 | 未确认时必须空；不使用当前运行时间补齐 |
| 核心状态 | `用户声明手工下单成功` | bool 或空 | 重新计算为 false/未发生；未知不得转 true |
| 核心状态 | `阻断原因` | 稳定代码列表 | 记录所有已评估失败项，不只保留最后一个错误 |
| 核心状态 | `数据状态` | complete/blocked/diagnostic_only 等 | 不得把 diagnostic complete 伪装成 execution complete |
| NAV/公司行为 | `净值日期` | date | 缺失、未完成或不可见阻断 `data_fresh_and_visible` |
| NAV/公司行为 | `净值可见时间 (visible_datetime)` | 可校验时区 datetime | 缺失、晚于截止、时区不明阻断 |
| NAV/公司行为 | `净值口径` | `unit_nav` 或已明确证实的执行口径 | `acc_nav_research_only` 不能填入 |
| NAV/公司行为 | `分红/公司行为语义状态` | complete/unknown/invalid | unknown 阻断 `corporate_action_semantics_valid` |
| 渠道规则 | `申购平台/销售渠道` | 精确身份 | 缺失或不适用阻断 |
| 渠道规则 | `渠道特定起购额_元` | 有限、非负金额 | 未核验证据阻断 `limits_known` |
| 渠道规则 | `渠道特定费率` | 有限、非负；零也需显式证据 | 未知不当作 0 |
| 渠道规则 | `适用渠道限额` | 有限、已核验；“无限”不是默认值 | 缺失/过期/不适用阻断 `limits_known` |
| 渠道规则 | `渠道截止时间` | 有效 datetime/timezone | 未取证阻断 `data_fresh_and_visible`/`channel_rules_valid` |
| 渠道规则 | `渠道确认日` | 已核验规则字段 | 缺失阻断 |
| 渠道规则 | `渠道结算日` | 已核验规则字段 | 缺失阻断 |
| 渠道规则 | `确认 NAV 口径` | 渠道明确字段 | 缺失或与执行 NAV 不一致阻断 |
| 渠道规则 | `channel_rule_source_identity` | 非空 | 缺失阻断 |
| 渠道规则 | `channel_rule_effective_datetime` | datetime | 缺失/未来/不适用阻断 |
| 渠道规则 | `channel_rule_available_datetime` | datetime <= cutoff | 缺失/晚于 cutoff 阻断 |
| 渠道规则 | `channel_rule_expiry_datetime` | expiry > decision or explicit expired | 缺失或过期阻断 |
| 渠道规则 | `source_checksum_or_reference` | 非空校验引用 | 缺失阻断 |
| 申购/费用 | `申购状态` | canonical open/paused/closed/unknown | 只有明确 open 才可能 `purchase_open=true` |
| 申购/费用 | `申购状态有效时间` | 有效期和可见时间 | 缺失/过期/不可见阻断 |
| 申购/费用 | `购买起点_元` | 合同 10 元下限和渠道规则取较严者 | 未知阻断；不自动补足 |
| 申购/费用 | `申购费率及现金口径` | 费率、扣款时点、是否计入现金流 | 未知或可能重复计算阻断 |
| 预算/现金 | `市场输入最新日期` | 诊断/数据证据日期 | 不能单独解除严格方案 A |
| 预算/现金 | `各输入陈旧天数` | 来源定义的年龄 | 不能用默认 lag 伪造 |
| 预算/现金 | `总资金池变更金额` | 用户事件金额 | 无确认记录阻断 `budget_confirmed` |
| 预算/现金 | `总资金池余额` | 用户确认的有限非负金额 | 未确认、负数、NaN/inf 阻断 |
| 预算/现金 | `总资金池余额 as_of_datetime` | datetime | 缺失/晚于截止/时区不明阻断 |
| 预算/现金 | `总资金池确认时间` | datetime | 缺失阻断 |
| 预算/现金 | `本次资金分配自然日天数` | 用户输入的正整数 | 缺失、过期、隐式延长阻断 |
| 预算/现金 | `本次资金分配剩余余额` | 有限非负金额 | 不一致或未知阻断 |
| 预算/现金 | `现金流确认金额` | 用户确认金额 | 缺失或不可核对阻断 |
| 预算/现金 | `现金流 as_of_datetime` | datetime | 缺失/过期阻断 |
| 预算/现金 | `现金流确认时间` | datetime | 缺失阻断 |
| 预算/现金 | `实际可用现金` | authority 对应的有限非负金额 | 未知、过期或不足阻断 |
| 预算/现金 | `现金 authority` | 平台/对账单等来源身份 | 缺失阻断 |
| 预算/现金 | `现金 as_of_datetime` | datetime | 缺失/时区不明阻断 |
| 预算/现金 | `现金人工确认时间` | datetime | 缺失阻断 |
| 限额/暂停/证据 | `适用渠道限额` | 与渠道表保持一致 | 任何一处未知都不能开放 |
| 限额/暂停/证据 | `限额共享状态` | known shared/known independent/unknown | unknown 阻断，不自动合并或拆单 |
| 限额/暂停/证据 | `限额证据状态` | complete/expired/unknown | 非 complete 阻断 |
| 限额/暂停/证据 | `暂停状态` | 合同级/非评分运行暂停 | 只有明确合同级状态影响 `not_paused` |
| 限额/暂停/证据 | `暂停/恢复原因` | 可追溯原因 | 评分、防微笑、K 线原因只诊断 |
| 限额/暂停/证据 | `持仓/成本/现金确认截至时间` | position/cash display metadata | 不能替代现金 authority/as-of |
| 限额/暂停/证据 | `数据缺失字段` | 稳定字段名列表 | 每个 fail-closed 缺口都写入 |
| 限额/暂停/证据 | `数据来源和校验标识` | source/effective/visible/checksum refs | 缺失时不能标为 execution complete |

## 6. 两层公式和逐门禁 fail-closed 决策表

### 6.1 `eligible` 原样公式

实现必须使用冻结合同原式，不增加评分、K 线、政策或 position 字段：

```text
eligible =
    contract_ready
    and code_ready
    and budget_confirmed
    and duration_valid
    and cash_fresh_and_sufficient
    and data_fresh_and_visible
    and corporate_action_semantics_valid
    and channel_rules_valid
    and purchase_open
    and fee_known
    and limits_known
    and not_paused
```

字段 schema 校验是每个门禁的输入前置校验，不是对合同公式增加一个未经合同定义的新业务条件。任何无法证明为 true 的值，包括 `None`、空串、NaN、正负无穷、未知枚举、缺失时间或不适用证据，都按 false 计算。

| 门禁 | 只有在以下条件全部成立时为 true | 以下任一情况为 false | 对金额、诊断和评分的影响 |
| --- | --- | --- | --- |
| `contract_ready` | 从 Current Snapshot/正式运行状态读取到已验收的冻结合同；不解析 candidate 标签覆盖当前状态 | 状态缺失、candidate 文本自称 ready、合同 id/version/hash 不匹配 | `eligible=false`、金额 0、人工执行“否”；记录合同状态阻断 |
| `code_ready` | 后续实现完整覆盖本设计并通过合同 fixture 测试，且运行状态明确为 true | 当前阶段设计尚未实现/未通过测试；当前实际值为 false | 永久阻断当前非零建议；诊断仍可只读生成 |
| `budget_confirmed` | 总资金池变更、余额、as-of、确认时间和本次分配余额可由用户事件核对，均有限且一致 | 未确认、余额不足、变更不一致、显式零余额或历史结果/运行参数代替 | 金额 0；不把 `cash_budget` 当总资金池；诊断可显示缺失 |
| `duration_valid` | 当前决策时间在用户确认的自然日分配区间内，无隐式延长 | 天数缺失/非正/过期/当前日期越界/使用默认周期 | 金额 0；不自动补充或强制花完余额 |
| `cash_fresh_and_sufficient` | authority、cash as-of、人工确认时间均存在且有效；现金覆盖候选买入金额及已知费用 | authority/时间缺失、过期、不可核对、金额不足、历史 ledger/本地 CSV 冒充现金 | 金额 0；position snapshot 不解除阻断；未知 fee 不得按 0 计算 |
| `data_fresh_and_visible` | NAV、申购状态、渠道规则、中国市场、海外市场、汇率、宏观和公司行为等严格方案 A 输入逐类满足证据周期、交易日、visible 和时区条件 | 任一类别缺证据、应更新未更新、不可见、过期、周末规则未取证、时区/修订语义未知 | 金额 0；不能以一日 lag、周末猜测或单一新鲜字段抵消 |
| `corporate_action_semantics_valid` | 当前评分所需的分红/公司行为类型、日期、生效/除权、现金/再投资、到账和可见信息完整 | 任一语义未知、事件未闭合、到账/再投资未验证、用净值缺行或中性值猜测 | 金额 0；公司行为不能降级成普通 diagnostic |
| `channel_rules_valid` | 渠道 identity、适用范围、effective/available/expiry、校验引用、截止/确认/结算和确认 NAV 口径完整 | 任一缺失、过期、未来、渠道不适用、可见时间晚于 cutoff、规则引用不可核对 | 金额 0；不能用 wrapper 常数替代渠道规则 |
| `purchase_open` | 当前适用渠道有在有效期内、截止前可见的 canonical `OPEN` 状态 | `None`、空串、`未知`、未枚举文本、暂停、关闭、过期、不可见或渠道不明 | 金额 0；未知不等于开放 |
| `fee_known` | 申购费率及现金损耗口径有当前适用证据；显式 0 也必须有证据且无重复计算 | NaN/inf/缺失、过期、持续费用扣款语义未知、无法证明未重复计算 | 金额 0；不得使用 `fee_rate=0.0` 默认 |
| `limits_known` | 用户 10 元下限、渠道起购额、取整、适用限额、共享状态和证据全部已知且适用 | 缺失/过期/NaN/inf、默认最小额、无限额字样无证据、共享关系未知 | 金额 0；不向上补足，不把限额当用户预算 |
| `not_paused` | 没有用户明确记录的合同级/非评分运行暂停 | 明确合同暂停、余额耗尽或其他合同级暂停 | 金额 0；评分/防微笑/K 线/政策不能翻转该值 |

评估器应计算并保留全部门禁及全部阻断原因，而不是遇到第一个 false 就丢失其余证据。最终布尔结果仍是严格 AND。

### 6.2 逐字段的数值和时间统一规则

| 输入类别 | 合法条件 | 不合法时的确定结果 |
| --- | --- | --- |
| 金额、费率、限额、NAV、份额 | 可解析为有限数；执行 NAV 为正；金额和费用不使用隐式负值 | 对应 gate false；金额 0；写入字段名和 `NON_FINITE_OR_INVALID_NUMBER` |
| `NaN`、`+inf`、`-inf`、不可解析字符串 | 一律 unknown/invalid | 不转换为 50、最低金额、0 费、无限额或开放 |
| 费用显式为 0 | 只有渠道证据明确“0”才是 known | 没有证据时仍是 unknown，`fee_known=false` |
| 限额显式为 0 | 若证据明确是当前渠道限额，`limits_known` 可为 true，但最终候选金额不能为正 | 不把 0 当无限额；不向上补足 |
| `None`/空串/`未知` | 对执行关键字段均是 false/unknown | `eligible=false`；保留缺失原因 |
| datetime | 可解析、时区可核验、不得晚于 decision cutoff；expiry 必须未过期 | 对应 fresh/channel/duration/cash gate false |
| 观察 lag | 只能作为诊断列 | 不得作为严格方案 A 的最大年龄或可见证明 |

### 6.3 `ledger_write_allowed` 原样公式

真实账本写入只能满足：

```text
ledger_write_allowed =
    eligible
    and 用户确认状态 == 已确认
    and 人工确认买入金额_元为有限正数
    and 确认时间存在
    and 用户声明手工下单成功
```

| 条件 | 通过条件 | 失败行为 |
| --- | --- | --- |
| `eligible` | 使用同一基金、同一决策日期、同一候选的 gate snapshot，全部 true | 不写账；即使用户声称已买入也只记录拒绝原因 |
| 用户确认状态 | 精确为 `已确认`，且绑定基金、日期和候选 | 未确认/拒绝/过期/未知不写 |
| 确认金额 | 用户实际确认金额为有限正数 | 0、负数、NaN、inf、缺失不写；不读取模型金额 |
| 确认时间 | 用户确认事件提供可解析且有时区的时间 | 不用运行时间、CSV 日期或 trade date 补齐 |
| 手工下单成功 | 明确 `true`，来自点击“已买入”或等价事件 | false、空、未知不写；查看/重新计算不算成功 |

写入交易必须使用确认金额和确认时间，并保存 event id、基金、日期、实际渠道、已确认 NAV 口径和证据引用。`execution_score` 可以作为只读诊断引用，不能作为写账授权或金额来源。

## 7. 金额责任和 11-A 隔离

冻结合同只冻结了门禁和边界，没有授权把 wrapper 的 `fixed/min/max/cash_budget` 或评分映射升级为用户决定。尤其是 PDS-02A-11 的 11-A 明确要求评分、防追高、防微笑、K 线和政策信号只能诊断。

因此后续实现必须把以下三类值分开：

1. `diagnostic_model_amount`：现有回测/评分路径可计算的观察值，仅用于解释和回归诊断。
2. `contract_candidate_amount`：只能来自合同已经定义并由用户/证据明确提供的金额分配输入，不能来自 score、pause、wrapper 默认或历史结果。
3. `建议买入金额_元`：只有合同 gate、当前非零 kill switch 和合法的合同 candidate amount 都允许时才可为正；否则为 0。

当前冻结合同没有给出一个可由评分推导的非零金额公式。故设计不新增金额语义：在没有合同-owned candidate amount 时，`建议买入金额_元=0`，同时仍输出诊断模型值（明确标为 diagnostic）。`eligible=true` 也不能被反向解释成“必然有正金额”；它只是资格门禁。

实施硬规则：

- `score_to_amount`、`pause_dynamic_amounts`、`build_anti_smile_guard`、K 线、政策、A 股状态或 `purchase_execution_status` 不得进入合同金额。
- 评分变化、评分缺失、评分极端值只能改变诊断字段和诊断缺失原因，不能改变 `eligible`、`not_paused` 或合同金额。
- 现有 `pause_state=暂停` 如果只是评分产生，必须输出为 diagnostic；只有用户明确的合同级暂停才可以令 `not_paused=false`。
- `acc_nav_research_only` 只允许进入研究说明字段；`净值口径` 和账本 NAV 必须是 `unit_nav` 或渠道明确确认的执行口径。

## 8. 重新计算和“已买入”事件的分离时序

### 8.1 重新计算时序：只生成建议/诊断

```text
用户点击“重新计算”
  1. 校验 fund_code 只在 {012922, 021842}
  2. 读取当前运行状态、用户预算/期限/现金快照和外部证据包
  3. 读取 NAV/市场/公司行为/申购状态；校验 strict A
  4. 计算 score/K 线/政策/防微笑等 diagnostic sidecar（可缺失，但必须标记）
  5. 组装不依赖评分的 contract candidate input；没有合同金额来源则保持空/0
  6. 评估全部 eligible gates 和阻断原因
  7. 输出一行 DailyRecommendationRow：未确认、确认金额空、确认时间空、成功声明 false、ledger_write_allowed=false
  8. 可写入建议/诊断 CSV 和明确标为诊断的 snapshot/factor；不得调用 insert_trade/record_trade
```

第 8 步的 snapshot/factor 仅是诊断或 position-aware 展示；测试必须证明 `trades` 表行数不变。重新计算两次也不得产生真实账本副作用。

### 8.2 用户手工下单成功后的确认时序

```text
用户查看候选并在平台手工下单
  -> 用户提交“已确认” + 实际金额 + 确认时间 + 手工下单成功
  -> 绑定 fund/date/candidate_id/channel/NAV basis/evidence
  -> 重新校验 ledger_write_allowed
  -> true: 原子写入一条 confirmed buy ledger event
  -> false: 不写真实账本，返回全部阻断原因
```

确认事件不得通过“重新计算完成”“CSV 存在”“金额大于 0”“position snapshot 更新”或 `record-dca` 的自动后续动作推导。`ledger_write_allowed=false` 时不能写入任何真实交易行；可以记录一个不含交易副作用的拒绝诊断。

## 9. Fixture-only 测试矩阵

后续代码单元应新增合同专用测试文件和临时 fixture；本设计阶段不创建它们。所有测试必须：

- 只用内存对象、仓库内静态 fixture 或 `tmp_path` 临时 SQLite/CSV；不得联网、调用 AkShare、调用外部渠道、运行真实 wrapper、运行日策略、回测或数据更新。
- 将 `RESULTS_DIR`、`DATA_DIR`、`DB_PATH` 和 ledger writer 指向临时目录/spy。
- 对每个 fail-closed case 同时断言 `eligible`、`建议买入金额_元`、`允许人工执行`、`ledger_write_allowed` 和 `阻断原因`。
- 对写账用 spy 或临时 `trades` 表断言副作用，不读取工作区真实账本。

### 9.1 纯 schema、范围和数值 fixture

| ID | fixture 变化 | 必须断言 |
| --- | --- | --- |
| S-01 | 完整最小 row，fund `012922` | schema 通过；代码不参与时 gate 结果按输入状态计算；输出字段齐全 |
| S-02 | 完整最小 row，fund `021842` | 同 S-01；不会因基金角色/优先级改变公式 |
| S-03 | fund `017641`、任意其他 6 位代码、空代码 | 入口拒绝或 blocked；不创建非零建议；不得从 config override 放行 |
| S-04 | 每个有限数执行字段依次替换为 `None`、空串、NaN、+inf、-inf、非法字符串 | 对应 gate false；金额 0；不补 50、最低金额、0 费或无限额 |
| S-05 | NAV 为 0/负数或不可见 | `data_fresh_and_visible=false`；不计算可写账本份额 |
| S-06 | visible datetime 缺失、晚于 cutoff、无时区、不可解析 | strict A false；`数据缺失字段` 含对应字段 |
| S-07 | `acc_nav` 存在但只有研究标签 | 输出 `acc_nav_research_only` 研究字段；`净值口径` 不得为 adjusted_nav；执行/账本入口拒绝把它当 NAV |
| S-08 | `nav_basis="adjusted_nav"` 但没有渠道证据 | blocked；不得根据字段名自我批准 |

### 9.2 逐门禁 truth-table fixture

构造一个仅用于纯函数测试的“除目标门禁外全部为 true”的基线。每次只把一项改成 false 或 unknown：

| ID | 置 false/unknown 的门禁 | 必须断言 |
| --- | --- | --- |
| G-01 | `contract_ready=false` | `eligible=false`，金额 0，人工执行“否”，原因含 contract blocker |
| G-02 | `code_ready=false` | 同上；与当前运行状态一致 |
| G-03 | `budget_confirmed=false`，包括显式零余额和余额不一致 | 金额 0；不读取 `cash_budget` 解除 |
| G-04 | `duration_valid=false`，包括缺失、过期、隐式延长 | 金额 0；不自动续期 |
| G-05 | `cash_fresh_and_sufficient=false`，分别覆盖 authority/as-of/人工确认缺失、过期、余额不足 | 金额 0；position/ledger 历史不能解除 |
| G-06 | `data_fresh_and_visible=false`，分别覆盖每类 strict A evidence 缺失 | 金额 0；记录类别和字段原因 |
| G-07 | `corporate_action_semantics_valid=false` | 金额 0；不能把公司行为降成 score diagnostic |
| G-08 | `channel_rules_valid=false`，分别覆盖身份、effective、available、expiry、checksum、截止/确认/结算/NAV 口径 | 金额 0；不能用当前 wrapper 常数替代 |
| G-09 | `purchase_open=false`，状态为 None/空/未知/未枚举/暂停/关闭/过期 | 金额 0；未知绝不开放 |
| G-10 | `fee_known=false`，包括缺失、NaN、inf、可能重复扣费和无证据 0 | 金额 0；不使用 `fee_rate=0` |
| G-11 | `limits_known=false`，包括缺失/NaN/inf/无限额无证据/共享状态未知/取整缺失 | 金额 0；不补足、不拆单 |
| G-12 | `not_paused=false`，只使用显式合同级暂停 | 金额 0；评分暂停不应触发该 case |
| G-13 | 同时多个门禁 false | 仍为 false/0，并保留全部阻断原因，不只保留首个原因 |
| G-14 | 全部门禁 true 但 `nonzero_daily_amount_allowed=false` | 当前运行输出仍为金额 0、允许人工执行“否”；验证 kill switch 不改变 `eligible` 公式值 |

### 9.3 strict 方案 A fixture

| ID | 缺口 | 必须断言 |
| --- | --- | --- |
| A-01 | NAV 周期/基金日历未取证 | `data_fresh_and_visible=false`；不按自然日或默认 lag 放行 |
| A-02 | 申购状态超过一个已核验渠道交易日或有效期过期 | `purchase_open=false` 和 data blocker；不按开放处理 |
| A-03 | 渠道规则超过 7 个自然日、expiry 到期或 visible 缺失 | `channel_rules_valid=false`、`limits_known/fee_known` 不可被旧规则解除 |
| A-04 | 中国市场交易日/可见时间缺失或应更新未更新 | `data_fresh_and_visible=false`；周末猜测无效 |
| A-05 | 海外市场日历/时区/完成状态缺失 | 同上；不得用中国工作日替代 |
| A-06 | 汇率周期、币种或估值日期匹配关系未知 | 同上；不能用最近值猜测 |
| A-07 | 宏观低频来源周期、下一个应发布日或宽限工作日未取证 | 同上；低频不等于无限期有效 |
| A-08 | 公司行为事件未闭合、现金/再投资/到账语义缺失 | `corporate_action_semantics_valid=false`；不以无事件或中性值补齐 |
| A-09 | visible datetime 晚于 cutoff 或无可核验时区 | strict A false；不写“最新可见” |

### 9.4 11-A 诊断隔离 fixture

| ID | 诊断变化 | 必须断言 |
| --- | --- | --- |
| D-01 | score 从 0 改为 100 | 合同 candidate amount、`eligible`、`not_paused` 不变 |
| D-02 | score 缺失/NaN/inf，或 resonance 缺失 | 只改变 diagnostic value/missing reason；不产生最低额/正额 |
| D-03 | K 线、动量、趋势、波动率极端变化 | 不影响合同门禁或金额 |
| D-04 | 防微笑 active/reason 从 false 改为 true | 只改诊断字段；不把 `not_paused` 置 false，不修改合同金额 |
| D-05 | 旧 `pause_dynamic_amount` 从 0 改为 20 | 不影响合同金额和 `eligible`；旧字段不得被当作最终 amount |
| D-06 | 政策/A 股/GP/GA 旁路状态改变 | amount 和 eligible 不变；context 仍标明 diagnostic-only |
| D-07 | diagnostic 计算异常/缺失 | 非关键诊断展示标缺失；当前 PENDING/code blocker 仍使金额 0 |

### 9.5 重新计算无账本副作用 fixture

| ID | 操作 | 必须断言 |
| --- | --- | --- |
| R-01 | 对完整静态 fixture 调用 recompute 一次 | 产生建议/诊断 row；`ledger_write_allowed=false`；`trades` 行数不变 |
| R-02 | 对同一输入连续 recompute 两次 | 建议输出可按定义确定性复现；没有新增交易行或确认事件 |
| R-03 | 只改变 score/诊断字段后 recompute | 交易行数仍不变；最终合同金额仍 0/contract output invariant |
| R-04 | 调用 wrapper command builder/pipeline signal path 的静态入口 | 命令中不存在自动 `record-dca`；snapshot 不能触发 trade insert |
| R-05 | 只有旧 `today_buy_amount.csv`，缺少合同字段 | downstream 返回 blocked/unavailable/0；不得回退到旧正数 |
| R-06 | `portfolio.py`/API 读取 `eligible=false` 或 stage blocker row | 不返回 `execute`，不汇总正数 |

### 9.6 确认事件和真实账本 fixture

使用临时 SQLite，逐项验证写入边界：

| ID | 事件变化 | 必须断言 |
| --- | --- | --- |
| L-01 | `eligible=true`、已确认、有限正确认金额、确认时间存在、成功声明 true，所有绑定字段一致 | `ledger_write_allowed=true`；写一条实际确认金额交易，保存 event/channel/NAV basis/evidence metadata |
| L-02 | `eligible=false` 但其他确认字段完整 | 不写账 |
| L-03 | 用户状态未确认/拒绝/过期/未知 | 不写账；金额和时间不从 candidate 填充 |
| L-04 | 确认金额为 0、负数、NaN、+inf、-inf、非法文本 | 不写账 |
| L-05 | 确认时间缺失、不可解析、无时区 | 不写账 |
| L-06 | 手工下单成功为 false、空或未知 | 不写账；查看和重新计算不算成功 |
| L-07 | fund/date/amount/candidate checksum/channel/NAV basis 任一与候选不一致 | 不写账；返回 binding mismatch |
| L-08 | 诊断 model amount 与确认金额不同 | 写入确认金额，不写模型金额 |
| L-09 | 费用未证实或写账现金口径未知 | `eligible=false`/不写账；不固定 `fee=0.0` |
| L-10 | NAV 使用 `acc_nav_research_only`，无执行口径证据 | 不写账；研究字段不进入交易 NAV |
| L-11 | 同一 event id 重放 | 至多一条交易；第二次返回幂等结果，不产生重复行 |
| L-12 | 旧 ledger/positions snapshot 存在但没有新确认事件 | 不写账；旧状态只能用于 position-aware 展示 |

### 9.7 现有测试的迁移/隔离要求

- `tests/test_daily_strategy_math.py:65-72` 的“无申购状态按模型金额执行”必须在后续合同路径中被新 fail-closed 断言取代；若保留旧 helper 测试，必须标注为 legacy diagnostic，不得覆盖合同入口。
- `tests/test_daily_strategy_resonance.py:30-42` 的 50 分断言只能验证 diagnostic fallback 的展示隔离，不能再证明执行金额可用。
- `tests/test_daily_strategy_pause.py:23-72` 可以继续验证旧诊断函数本身，但必须增加 11-A 不变量测试，证明其输出不会进入合同金额、`eligible` 或 `not_paused`。
- `tests/test_daily_strategy_purchase_constraints.py` 当前验证历史约束/回测金额；未来必须另加 contract gate fixture，不能把历史限额结果当渠道证据。
- `tests/test_daily_pipeline.py` 当前验证 active position target；应增加只允许两个固定代码和不调用自动记账的断言。
- 当前没有覆盖 `record_dca_from_csv` 用户确认边界的合同测试；L-01 至 L-12 是必须补齐的最小 ledger fixture 集合。

## 10. 阶段 4 外部证据阻断项

本执行单元不联网、不抓取渠道，也不把已有本地观察值升级为证据。即使未来代码完全按本设计实现，以下阻断仍必须保留为 `PENDING_STAGE_4_EVIDENCE`：

1. 两只固定基金和实际人工申购渠道的渠道身份、起购额、费率、限额、限额共享关系、取整、截止、确认、结算和确认 NAV 口径。
2. 每类 strict A 输入的来源 identity、发布周期或交易日/节假日日历、expected update、实际 `visible_datetime`、时区和修订政策。
3. 当前申购状态的有效期、渠道可见时间和明确开放证明。
4. 申购费用、现金损耗、持续费用及是否已包含在 NAV/现金流中的可核验语义。
5. 分红/公司行为事件类型、除权/生效日、现金或再投资规则、份额/现金到账日、事件闭合和可见时间。
6. 实际可用现金的 authority、as-of、人工确认时间和与本次现金流的可核对关系。
7. `acc_nav_research_only` 仍不构成 adjusted NAV 执行证据；无论未来是否取得其他研究证据，都不得改名、暗示或作为执行 NAV。

没有上述证据时，相关 gate 必须 false；不得使用旧规则、默认 lag、周末猜测、零费、无限额、最低金额、50 分、历史 ledger 或本地 CSV 解除阻断。阶段 3 不启动阶段 4 取证，也不修改 Gate。

## 11. 当前不会产生非零建议的原因

在本执行单元结束时，每只固定基金的最终合同输出必须满足：

```text
建议买入金额_元 = 0
允许人工执行 = 否
ledger_write_allowed = false
```

原因是叠加的 fail-closed 条件，而不是评分结果：

- `code_ready=false`，阶段 3 只有设计，没有完成实现和对应测试。
- `nonzero_daily_amount_allowed=false`，这是 Current Snapshot 的明确运行 kill switch。
- `PENDING_STAGE_4_EVIDENCE` 使 strict A、渠道规则、申购状态、费用、限额和公司行为语义不能证明为 true。
- 现有 wrapper 的数值、`cash_budget`、`fee_rate=0`、历史 ledger、模型金额和评分暂停都不是用户确认或外部证据。
- 冻结合同未授权用评分生成金额；没有合同-owned candidate amount 时，不得自行发明 allocator。
- 任何未知状态、未知费用、未知限额、NaN/无穷值、缺失现金/时效/渠道/公司行为语义都独立足以阻断，不得被其他字段抵消。

因此，“未来代码设计完成”不等于“当前允许非零建议”。只有合同状态、代码验收、阶段 4 证据链和独立的非零授权状态都通过后，才可能进入后续验收；本设计不授予该状态。

## 12. 交付状态和残余风险

- 本文是阶段 3 设计提交，不是代码实现，不是测试结果，不是 Gate 解锁，也不是生产授权。
- 本执行单元实际新建且应保留的文件只有本文。
- 已运行的检查：目标文件发现、合同 SHA-256、初始 git status、静态源码/测试/配置读取、本文写入后的内容审阅和针对未跟踪新文件的 `git diff --no-index --numstat`/`git diff --no-index --check`（最终汇报需记录具体结果）。
- 未运行的检查：任何 Python 单元测试、策略运行、wrapper、daily pipeline、回测、寻优、数据更新、联网和渠道验证；原因是本单元明确禁止且没有代码实现可验收。
- 残余风险：后续实现若保留旧 wrapper、旧 API 回退、旧 `record-dca` 或旧评分金额路径中的任一条旁路，可能重新产生未经确认的正数建议或账本写入；必须以第 9 节 fixture 矩阵独立封口后再进入实现验收。
- 本文不报告 `accepted`；是否接受由独立 orchestrator 在用户验收后另行决定。
