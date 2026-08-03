# personal_daily_strategy_contract_decision_sheet_02a

- `execution_unit`: `personal_daily_strategy_contract_decision_sheet_02a`
- `execution_agent_status`: `finalized`
- `total_verdict`: `PERSONAL_STRATEGY_DECISION_SHEET_READY`
- `independent_acceptance`: pending scheduler review; this execution agent does not declare `accepted`
- `mode`: read-only decision-sheet preparation
- `contract_change`: none; this file exposes choices and does not freeze any user choice

## 1. Scope And Inherited Decisions

阶段 1 已由调度器 accepted，既有总裁决为 `DAILY_STRATEGY_DATA_INCOMPLETE`。本单元只依据 `docs/project_memory.md` 的 `Current Snapshot` 和 `Personal Daily Strategy Local Data Inventory Cutpoint`，检查指定 wrapper、配置、每日策略参数及必要的账本字段定义；没有重新执行阶段 1 的全量盘点、网络抓取、回测、优化或日执行。

以下事实已经冻结，本单元不重新提问：

- 基金固定为 `012922`、`021842`。
- 第一版只输出每日买入金额，必须由用户人工确认。
- 不卖出、不调仓、不做 T、不自动下单、不优化参数，不改变 Gate、部署或生产状态。
- 优先使用免费公开单位净值和公开规则。
- 数据陈旧、申购受限或关键输入异常时不得给出非零金额。
- `acc_nav` 只能标为 `acc_nav_research_only`，不得称为或暗示为 `adjusted_nav`。

本单元仍待用户决定的是 13 组合同字段。代码、wrapper 和本地文件中的数字都是观察值，尤其 `3000`、固定金额、动态上下限、日限额和暂停阈值均不代表用户决定。

## 2. Observed Runtime Values

| fund | observed wrapper values | interpretation |
|---|---|---|
| `012922` | `cash_budget=3000`; `daily_purchase_limit=10`; `fixed=10`; `min_dynamic=5`; `max_dynamic=10`; `primary_strategy=dynamic`; `anti_smile_action=min`; pause/resume/normal=`32.5/37.5/42.5`; confirm=`2` | Existing runtime defaults only. Not a recommendation and not a user-confirmed budget, allocation, cap, or risk preference. |
| `021842` | `cash_budget=3000`; `daily_purchase_limit=100`; `fixed=20`; `min_dynamic=10`; `max_dynamic=20`; `primary_strategy=pause_dynamic`; `anti_smile_action=pause`; pause/resume/normal=`35/40/45`; confirm=`2` | Existing runtime defaults only. Not a recommendation and not a user-confirmed budget, allocation, cap, or risk preference. |

`core/config.py` also contains generic defaults such as `fee_rate=0.0`, one-day data lags, and another set of pause thresholds. These are implementation observations, not selected contract values. The wrapper values take precedence when the wrapper is run.

## 2A. Manual Purchase Channel Record

The following channel record is required separately for each fund. No inspected wrapper, configuration file or local ledger establishes the user's actual manual purchase platform or sales channel, so the entries remain explicit user-input placeholders. AkShare/API access is a data route, not a manual sales channel and must not be substituted for one.

| fund | 人工申购平台/销售渠道 | 渠道特定起购额 | 渠道特定费率 | 渠道特定限额 | 渠道截止时间 | 确认日 | 结算日 | 确认 NAV 口径 | `channel_rule_source_identity` | `channel_rule_effective_datetime` | `channel_rule_available_datetime` | `channel_rule_expiry_datetime` | `source_checksum_or_reference` |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `012922` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` |
| `021842` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` | `UNKNOWN_USER_INPUT_REQUIRED` |

For each row, the user must provide the channel name, whether the limit is per day or per order, the timezone of the cutoff, what the confirmation date means, the settlement-date convention, the confirmed NAV field, `channel_rule_source_identity`, `channel_rule_effective_datetime`, `channel_rule_available_datetime`, `channel_rule_expiry_datetime` and `source_checksum_or_reference`. Any unknown evidence field keeps that fund's channel rule unverified and blocks that fund's non-zero suggestion. An execution record may use `unit_nav` only when the channel confirms that basis; `acc_nav_research_only` is not an execution NAV and must never be renamed `adjusted_nav`.

## 2B. Dependency Classification

The daily amount has a smaller dependency set than historical reporting or position reconciliation. A missing dependency blocks only the output classes that actually use it.

| classification | meaning | examples in this sheet |
|---|---|---|
| `execution_critical` | Required to qualify a current manual buy-amount suggestion before user confirmation. Failure makes the affected fund's suggested amount zero and `允许人工执行=否`. | monthly budget, actual available cash and its authority/time fields, allocation/caps, current visible NAV, current dividend/corporate-action semantics used by scoring, channel purchase status, channel minimum/fee/limit/cutoff/confirmed NAV basis and evidence timestamps, declared market inputs, staleness and missing rules, pause state |
| `historical_backtest_only` | Used for historical return, total-return or backtest interpretation only after the affected data path is isolated from current scoring by a later code-and-test-verified stage-3 change. | historical `acc_nav_research_only` comparison, historical dividend/reinvestment reporting after isolation, XIRR and backtest metrics |
| `position_aware_only` | Used only when the user asks the output to incorporate confirmed holdings, cost or position reconciliation. Actual available cash is not in this class. | real shares, cost basis, current position snapshot, optional position cap |
| `diagnostic_only` | Explanatory or comparison context that must not independently authorize or block a current amount. | factor details, score/regime explanations, dry-run T fields, structural comparison warnings |

`持仓`和`成本`不再对所有每日金额一律阻断，保持 `position_aware_only`。月度预算和实际可用现金都是 `execution_critical`；实际可用现金未知、陈旧或小于建议现金流时，建议金额为 `0` 且 `允许人工执行=否`。当前评分直接使用 unit NAV 的收益、回撤、动量和波动率，因此当前分红/公司行为语义也是 `execution_critical`；只有未来阶段 3 经代码和测试验证，隔离所有受影响评分组件后，才可将不再被当前评分使用的历史分红链降为 `historical_backtest_only`。

## 3. Decision Items

### PDS-02A-01

- `decision_id`: `PDS-02A-01`
- `already_frozen_or_user_choice`: The two funds and manual-buy boundary are frozen; the monthly money amount is a user choice. `3000` is an observed default only. Dependency classification: `execution_critical`.
- `question`: 你每月实际愿意用于 `012922` 和 `021842` 的总预算是多少人民币？该金额是否为每月固定上限？
- `observed_current_value`: Both wrappers pass `--cash-budget 3000`; `core/config.py` has `cash_budget=None` by default. No user confirmation is present in the inspected evidence.
- `recommended_safe_option`: Do not recommend or infer a money amount. Require an explicit user-entered amount or an explicit zero/disabled choice; until then, treat the usable budget as unavailable and emit no non-zero amount.
- `available_options`: User fills `____ 元/月`; user explicitly confirms the observed `3000 元/月`; user explicitly selects `0 元/月` or disabled. None is preselected.
- `effect_on_daily_amount`: Sets the total monthly spending ceiling and the remaining budget available to both funds; it can reduce an otherwise positive model amount to zero.
- `blocking_if_unanswered`: Yes. No non-zero daily amount can be authorized without a user-confirmed budget.
- `evidence_path`: `docs/project_memory.md:249-262`; `run_yfd_012922.bat:12`; `run_guofu_021842.bat:12`; `core/config.py:254-255`

### PDS-02A-02

- `decision_id`: `PDS-02A-02`
- `already_frozen_or_user_choice`: The no-automatic-order boundary is frozen; replenishment policy is a user choice. Dependency classification: `execution_critical`.
- `question`: 预算多久补充一次、补充日是哪一天、使用哪个时区、遇节假日如何顺延，以及当月未用预算是否结转？
- `observed_current_value`: The wrappers provide one-run `cash_budget=3000`; no replenishment frequency, replenishment date, timezone, holiday rule, or carryover field exists in the inspected path.
- `recommended_safe_option`: Require all five fields explicitly. Before a confirmed replenishment event, do not assume fresh cash; on an unanswered schedule, do not run and do not auto-carry budget into a later period.
- `available_options`: Fill `frequency=____`; `replenishment_day=____`; `timezone=____`; holiday rule=`顺延/提前/跳过`; unused budget=`结转/不结转`. Manual replenishment before a run is also available.
- `effect_on_daily_amount`: Determines whether remaining monthly budget exists on the decision date and whether an old unused balance may be spent; it can make the amount zero.
- `blocking_if_unanswered`: Yes. A one-run budget cannot be treated as a recurring personal cash plan.
- `evidence_path`: `docs/project_memory.md:249-262`; `run_yfd_012922.bat:12`; `run_guofu_021842.bat:12`

### PDS-02A-03

- `decision_id`: `PDS-02A-03`
- `already_frozen_or_user_choice`: Fund codes are frozen; allocation and all cap values are user choices. Existing daily purchase limits are source/runtime observations, not user caps. Dependency classification: `execution_critical`.
- `question`: 两基金如何分配月度预算？每只基金的月度上限、单日上限和两基金合计单日上限分别是多少？
- `observed_current_value`: Wrapper/model amounts are `012922: fixed 10, dynamic 5-10` and `021842: fixed 20, dynamic 10-20`. Runtime daily-limit overrides are `012922=10` and `021842=100`. No per-fund monthly cap or combined daily cap is present in the inspected path.
- `recommended_safe_option`: Do not recommend amounts or infer a ratio. Require explicit per-fund allocation plus per-fund monthly cap, per-fund daily cap, and combined daily cap; any missing cap needed for the requested mode blocks non-zero output.
- `available_options`: Absolute allocation `012922=____`, `021842=____`; percentage allocation `012922=____%`, `021842=____%`; one fund explicitly disabled; user-filled per-fund monthly and daily caps plus a combined daily cap.
- `effect_on_daily_amount`: Applies the split and the smallest applicable cap. A provider daily limit is an external constraint and cannot be silently treated as the user's preferred allocation.
- `blocking_if_unanswered`: Yes for any fund that could otherwise receive a non-zero amount. No amount is assigned by role labels such as “主仓” or “辅仓”.
- `evidence_path`: `run_yfd_012922.bat:12,15`; `run_guofu_021842.bat:12,15`; `core/config.py:30-81,85`; `core/config.py:254-255`

### PDS-02A-04

- `decision_id`: `PDS-02A-04`
- `already_frozen_or_user_choice`: The two fund codes are frozen; minimum purchase, rounding and below-minimum behavior are user/contract choices subject to the fund's current published rule. Dependency classification: `execution_critical`.
- `question`: 两基金最低购买额分别是多少？金额按元、分还是其他最小单位取整？金额低于起购额时是否明确不买？
- `observed_current_value`: Model minimums are `5` for `012922` and `10` for `021842`; purchase-constraint rows may carry a separate `min_purchase_amount`. Current amount math is floating point; DB persistence rounds amount to 2 decimals and shares to 4 decimals. The channel rule table has no verified source identity, effective/available/expiry datetime or checksum/reference for either fund.
- `recommended_safe_option`: Use the current effective published purchase minimum only when the channel rule has complete source identity, effective datetime, available datetime, expiry datetime and checksum/reference. Round only according to the actual transaction rule; if the proposed amount is below the minimum, output zero rather than round up or silently increase it. Unknown rule value or evidence means zero for that fund.
- `available_options`: Fill each fund's minimum; rounding=`分/元/基金规则`; below minimum=`不买/等待并入后续预算/人工另行确认`; and fill `channel_rule_source_identity`, `channel_rule_effective_datetime`, `channel_rule_available_datetime`, `channel_rule_expiry_datetime`, `source_checksum_or_reference`.
- `effect_on_daily_amount`: A positive model amount may become zero when it is below the effective minimum or when the channel rule evidence cannot establish that the minimum is valid on the decision date; rounding changes the final manual amount and budget consumption.
- `blocking_if_unanswered`: Yes when a positive amount would be produced. No automatic round-up or use of an undated channel rule is allowed.
- `evidence_path`: `strategies/daily_strategy.py:488-503`; `strategies/daily_strategy.py:705-709`; `strategies/ledger.py:202-211`; `core/db.py:262-305`

### PDS-02A-05

- `decision_id`: `PDS-02A-05`
- `already_frozen_or_user_choice`: No fee treatment has been frozen. The no-selling boundary is frozen, but purchase-fee cash treatment and the treatment of ongoing fund expenses require an explicit contract. Dependency classification: `execution_critical`.
- `question`: 申购费是否按现金额外支出计入预算？管理费、托管费和销售服务费是否只通过基金公布的 NAV 体现，还是有另行现金扣款？费用未知时如何处理？两基金各自的人工申购平台/销售渠道及渠道费率、起购额、限额如何确认？渠道规则的来源、有效/可见/失效时点和校验引用是什么？
- `observed_current_value`: `BacktestConfig.fee_rate=0.0`; the wrappers do not pass `--fee-rate`; the strategy calculates `fee=amount * fee_rate` and `cash_flow=amount + fee`. Existing DCA ledger recording writes `fee=0.0`. A purchase-status field for `purchase_fee_pct` may be reported, but it is not a user-confirmed cash-fee rule. For both `012922` and `021842`, the channel-specific platform, fee, minimum, limit, cutoff, confirmation date, settlement date, confirmed NAV basis and five channel-rule evidence fields are `UNKNOWN_USER_INPUT_REQUIRED` in the channel record above.
- `recommended_safe_option`: Treat a known channel-specific purchase fee as an additional cash outflow within the relevant budget. Treat ongoing fund expenses as NAV-embedded only when the published source supports that statement; do not double-count them. If the applicable channel, purchase fee, cash basis or any channel-rule evidence field is unknown, output zero for that fund and mark `费用或渠道规则未知`, never silently use zero.
- `available_options`: For each fund fill `人工申购平台/销售渠道`; purchase fee=`现金额外计入预算/从买入金额内扣/按渠道规则逐笔确认`; ongoing costs=`仅通过 NAV 体现/另有明确现金扣款规则`; unknown-fee behavior=`不买/人工补充证据后再决定`; and provide `channel_rule_source_identity`, `channel_rule_effective_datetime`, `channel_rule_available_datetime`, `channel_rule_expiry_datetime`, `source_checksum_or_reference`.
- `effect_on_daily_amount`: A cash fee reduces the amount that can be bought under a fixed budget; an unknown fee or unproven channel rule blocks a non-zero amount for the affected fund.
- `blocking_if_unanswered`: Yes for non-zero output, because `fee_rate=0.0` is only an implementation default.
- `evidence_path`: `docs/project_memory.md:249-256`; `core/config.py:245`; `strategies/daily_strategy.py:1683,1878-1886`; `strategies/daily_strategy.py:705-706`; `strategies/ledger.py:202-211`

### PDS-02A-06

- `decision_id`: `PDS-02A-06`
- `already_frozen_or_user_choice`: No dividend treatment has been frozen; selling and T-trading remain prohibited. Under the current scoring path, dependency classification is `execution_critical`; it may become `historical_backtest_only` only after a future stage-3 code change and tests isolate every affected scoring component.
- `question`: 历史分红按现金分红还是再投资处理？若再投资，使用什么价格、在哪个生效日入账？现金分红何时进入可用现金？
- `observed_current_value`: The stage-1 cutpoint records that dividend events and a dividend/reinvestment chain are absent. The inspected ledger stores trades, NAV, shares, fee and note, but no dividend event field. `core/scoring.py:399-428` computes return, drawdown, momentum, volatility and `fund_nav_score` directly from unit `nav`, so an unhandled ex-dividend jump can change the current execution score.
- `recommended_safe_option`: Require trusted current dividend/corporate-action semantics, effective dates and visible source evidence before using the current score for a non-zero amount. Until that evidence exists, fail closed with `建议买入金额=0` and `允许人工执行=否`; do not infer extra shares or cash. Only after stage 3 changes code and tests to isolate all affected score components may the remaining historical dividend chain be classified as `historical_backtest_only`.
- `available_options`: `现金分红`; `按基金规则再投资`; `现金默认、用户逐笔确认再投资`; plus explicit reinvestment price field, effective date field and cash-availability date field.
- `effect_on_daily_amount`: Under the current unit-NAV scoring path, missing, stale or semantically untrusted dividend/corporate-action data can change the execution score, so it forces the affected fund's amount to zero.
- `blocking_if_unanswered`: Yes for the current execution path. It may be downgraded only after a stage-3 code-and-test verification proves that all affected score components are removed or isolated; position-aware cash/share reconciliation remains separately conditional.
- `evidence_path`: `docs/project_memory.md:257-262`; `core/db.py:16-52`; `strategies/ledger.py:42-62`

### PDS-02A-07

- `decision_id`: `PDS-02A-07`
- `already_frozen_or_user_choice`: Manual confirmation and no automatic order are frozen; the clock, cutoff and signal/order-day mapping are user choices constrained by public visibility. Dependency classification: `execution_critical`.
- `question`: 每日何时运行？两基金各自人工申购平台/销售渠道的截止时间、确认日、结算日是什么？信号日、下单日和允许使用的数据时点如何定义？时区是否固定为 `Asia/Shanghai`？渠道规则的来源和五个证据时点/引用是什么？
- `observed_current_value`: Wrappers have no clock, cutoff or holiday calendar. Both pass one-day signal lag and one-day fund-NAV signal lag. The stage-1 cutpoint says a real China/overseas QDII valuation, publication, visible and confirmation calendar is absent. Channel-specific cutoff, confirmation date, settlement date, confirmed NAV basis and all five channel-rule evidence fields are unknown for both funds.
- `recommended_safe_option`: Use a fixed timezone and cutoff chosen by the user for each channel; only use data whose public visible timestamp is at or before that cutoff. Define signal day as the last fully visible eligible day and manual order day as the next allowed purchase day. Unknown channel timing, confirmation date, settlement date, NAV basis or rule evidence blocks non-zero output for that fund.
- `available_options`: Fill per fund `人工申购平台/销售渠道=____`; `run_time=____`; `timezone=____`; `purchase_cutoff=____`; `确认日=____`; `结算日=____`; `确认 NAV 口径=unit_nav/其他经渠道确认字段`; `channel_rule_source_identity=____`; `channel_rule_effective_datetime=____`; `channel_rule_available_datetime=____`; `channel_rule_expiry_datetime=____`; `source_checksum_or_reference=____`; signal day=`last visible day/previous trading day`; order day=`same eligible day/next eligible day`; data cutoff=`visible timestamp <= cutoff`.
- `effect_on_daily_amount`: Controls whether today's score and NAV are eligible. Data arriving after cutoff must not affect today's amount.
- `blocking_if_unanswered`: Yes. Same-day NAV or a future-visible input cannot be used as if it were known before manual confirmation.
- `evidence_path`: `docs/project_memory.md:244-260`; `run_yfd_012922.bat:15`; `run_guofu_021842.bat:15`; `strategies/daily_strategy.py:389-391`

### PDS-02A-08

- `decision_id`: `PDS-02A-08`
- `already_frozen_or_user_choice`: The requirement to stop on stale data is frozen; the maximum age for each input class is a user/contract choice. Dependency classification: `execution_critical`.
- `question`: NAV、申购状态、市场输入各自允许的最大陈旧天数分别是多少？按自然日还是交易日计算？
- `observed_current_value`: Configured availability lags include one day for US market, FX, local, macro and fund-NAV signal data, and 30 days for Shiller data. These are source lags, not the requested maximum-staleness contract. The stage-1 audit also records stale inputs as a current gap.
- `recommended_safe_option`: Set separate maximum ages for NAV, purchase status and every market input used for the amount; fail closed when any required input exceeds its own limit. Do not collapse source lag and user maximum age into one number.
- `available_options`: Fill `NAV max age=____`; `purchase-status max age=____`; `market-input max age=____`; unit=`自然日/交易日`; optional input policy=`required/diagnostic-only`.
- `effect_on_daily_amount`: Any exceeded required age changes the output to zero and records the stale field; a fresh NAV does not make a stale purchase status safe.
- `blocking_if_unanswered`: Yes. No safe non-zero amount can be authorized without measurable staleness limits.
- `evidence_path`: `docs/project_memory.md:257-262`; `core/config.py:94-99,257-262`; `strategies/daily_strategy.py:173-174`

### PDS-02A-09

- `decision_id`: `PDS-02A-09`
- `already_frozen_or_user_choice`: The requirement for no non-zero amount on key execution anomalies is frozen; the exact behavior for each missing input class is a contract choice, with a safe recommendation below. Dependency classification: `execution_critical`; current dividend/corporate-action semantics are also `execution_critical` while unit-NAV scoring remains coupled; only isolated non-scoring fallbacks are `diagnostic_only`.
- `question`: 输入缺失时，是拒绝运行、有限前值填充，还是使用中性值？哪些字段允许仅用于诊断而不允许用于人工买入金额？
- `observed_current_value`: The current path fills missing/leading execution scores with `50.0`; optional market/factor inputs can be absent or neutralized. `core/scoring.py:399-428` also derives score components from unit NAV, so missing or untrusted dividend/corporate-action semantics are current execution-critical gaps. This is not a fail-closed actionable-output contract.
- `recommended_safe_option`: Fail closed for actionable output. Do not forward-fill a current NAV, purchase status, fee, budget, actual available cash, or current dividend/corporate-action semantics. A bounded previous value or neutral value may be used only for a clearly labelled diagnostic report and must force `允许人工执行=否`; it cannot feed the current score path.
- `available_options`: `缺关键字段即拒绝运行`; `仅对明确非关键诊断字段有限前值填充`; `中性值仅诊断`; current dividend/corporate-action semantics remain `execution_critical` until stage-3 code and tests isolate affected scoring components; no option may turn an unknown critical field into a positive manual amount.
- `effect_on_daily_amount`: Missing actual cash or current scoring-critical dividend/corporate-action semantics produces zero/blocked output; diagnostic fallback must never produce an executable non-zero amount.
- `blocking_if_unanswered`: Yes. This is a safety behavior, not a parameter to infer from current `fillna(50.0)` behavior.
- `evidence_path`: `docs/project_memory.md:44-51,249-256`; `strategies/daily_strategy.py:173,391,656`; `strategies/daily_strategy.py:888`

### PDS-02A-10

- `decision_id`: `PDS-02A-10`
- `already_frozen_or_user_choice`: No provider-status response rule has been frozen beyond the general no-non-zero safety boundary. Dependency classification: `execution_critical`.
- `question`: 申购状态未知、暂停/关闭申购、日限额未知或申购费未知时，输出什么？是否允许人工覆盖？覆盖需要什么证据和有效期？
- `observed_current_value`: The current main path tries a CSV or interface source and sets `purchase_status=None` on fetch failure; the wrapper can also provide a daily-limit override. The current implementation is therefore not an authority for a fail-closed unknown-status rule. The channel record also lacks verified `channel_rule_source_identity`, `channel_rule_effective_datetime`, `channel_rule_available_datetime`, `channel_rule_expiry_datetime` and `source_checksum_or_reference` for both funds.
- `recommended_safe_option`: For all four cases, output `建议买入金额=0`, `允许人工执行=否`, and a specific blocking reason for the affected fund. Do not interpret unknown as open, unknown limit as unlimited, or unknown fee as zero. Any override must be a user-confirmed, dated public/broker source with an explicit effective, available and expiry time plus checksum/reference.
- `available_options`: `未知状态=拒绝`; `暂停申购=拒绝`; `未知日限额=拒绝`; `未知费用=拒绝`; any unknown channel-rule evidence field=`拒绝`; after fresh evidence, use the published effective status and limit; no silent model-only fallback.
- `effect_on_daily_amount`: These states cap the amount at zero, even if the model score is positive.
- `blocking_if_unanswered`: Yes, always for the affected fund.
- `evidence_path`: `docs/project_memory.md:47-51,249-256`; `strategies/daily_strategy.py:1893-1928`; `strategies/daily_strategy.py:1517-1533,1616-1618`; `run_yfd_012922.bat:12`; `run_guofu_021842.bat:12`

### PDS-02A-11

- `decision_id`: `PDS-02A-11`
- `already_frozen_or_user_choice`: No threshold, confirmation count, pause action, resume rule or budget-exhaustion carryover rule is a user choice yet. The prohibition on T-trading and rebalancing is frozen. Dependency classification: `execution_critical`; score explanations remain `diagnostic_only`.
- `question`: 何时暂停、何时恢复、暂停期间是否为零、预算耗尽后何时恢复？暂停确认日数、恢复阈值、正常阈值和防微笑动作分别如何选择？
- `observed_current_value`: `012922` wrapper uses `32.5/2/37.5/42.5` with anti-smile action `min`; `021842` uses `35/2/40/45` with anti-smile action `pause`. Generic config defaults are `37.5/2/42.5/47.5`; anti-smile defaults include drawdown `-0.08`, trend `42`, resume trend `48`, action `min`. Current pause logic fills low/missing score to `50.0`, pauses after consecutive low scores, and sets amount to zero while paused. Budget remaining reaches zero in the one-run loop and is not replenished.
- `recommended_safe_option`: Do not carry any observed threshold forward as a user choice. Require explicit thresholds and confirmation count; while paused, budget-exhausted, or awaiting a fresh valid resume signal, output zero. Resume only under the confirmed rule and fresh data. Do not use optimization to choose these values.
- `available_options`: User fills `pause threshold=____`; `confirm days=____`; `resume threshold=____`; `normal threshold=____`; anti-smile action=`最低额/暂停`; budget exhausted=`停止至下次补充/人工确认后恢复`; resume=`规则触发/人工确认并有新数据`.
- `effect_on_daily_amount`: Changes positive model amounts to the configured minimum or zero, and controls when a zero state may return to a positive amount.
- `blocking_if_unanswered`: Yes for any pause-capable output. Existing hardcoded values may be displayed but cannot be silently frozen.
- `evidence_path`: `run_yfd_012922.bat:12,15`; `run_guofu_021842.bat:12,15`; `core/config.py:209-218,268-276`; `strategies/daily_strategy.py:166-223,688-709`

### PDS-02A-12

- `decision_id`: `PDS-02A-12`
- `already_frozen_or_user_choice`: The agent must not infer real holdings, cost, available cash or risk preference. The authority source and manual-confirmation procedure are user choices. Holdings, cost basis and position snapshot are `position_aware_only`; actual available cash is `execution_critical` for every non-zero suggestion.
- `question`: 实际可用现金门禁的 authority 是什么？其 `as_of_datetime` 和人工确认时间如何记录？现金未知、陈旧或小于建议现金流时是否必须归零？另行的真实持仓、成本和 position snapshot 权威来源是什么？
- `observed_current_value`: Local files are observations only, not proof of real holdings. `data/positions/012922_ledger.csv` has one observed `2026-06-26` buy row: amount `255.0`, NAV `4.8337`, shares `55.4937`, fee `0.0`. Its position snapshot shows total cost `255.0` and current value `286.86`, with `is_dry_run=True`. `data/positions/021842_ledger.csv` has one observed `2026-06-26` buy row: amount `150.0`, NAV `7.7832`, shares `19.2492`, fee `0.0`; its position snapshot shows total cost `150.0` and current value `159.2`, with `is_dry_run=True`. The SQLite schema stores trades and daily snapshots but has no available-cash field.
- `recommended_safe_option`: Separate the cash gate from position-aware data. For actual available cash, require a user-confirmed authority, `as_of_datetime` and manual confirmation time; if cash is unknown, stale or less than the proposed cash flow (`建议买入金额_元` plus known cash fee), set `建议买入金额=0` and `允许人工执行=否`. For holdings, cost basis and position snapshot, treat user-confirmed broker/platform records as authoritative for position-aware outputs; local CSV/SQLite records remain provisional and do not automatically zero the base amount.
- `available_options`: Cash gate=`authority=____`; `as_of_datetime=____`; `人工确认时间=____`; source=`券商/基金平台可用现金页面或对账单`; position-aware source=`券商/基金平台对账单/用户逐项确认的本地账本/人工输入并附来源和截至时间`; each position record must include fund code, shares, cost and correction process, but it is not a substitute for the actual-cash authority.
- `effect_on_daily_amount`: Actual available cash is an `execution_critical` gate: unknown, stale or insufficient cash makes the affected amount zero and `允许人工执行=否`. Holdings, cost basis and position snapshot affect only position-aware fields or an explicitly selected position gate.
- `blocking_if_unanswered`: Yes for the actual-cash gate and any selected position-aware output; no for the base amount solely because holdings, cost basis or position snapshot are unavailable.
- `evidence_path`: `strategies/ledger.py:32,42-62`; `core/db.py:12-52,262-305,359-451`; `data/positions/012922_ledger.csv`; `data/positions/012922_position.csv`; `data/positions/021842_ledger.csv`; `data/positions/021842_position.csv`

### PDS-02A-13

- `decision_id`: `PDS-02A-13`
- `already_frozen_or_user_choice`: The first-version manual-confirmation boundary and Chinese user-facing output are in scope; the final field list and the exact `允许人工执行` gate still require user confirmation. Dependency classification: `execution_critical` for qualification fields, including actual cash and current dividend/corporate-action semantics; holdings/cost/position remain `position_aware_only`.
- `question`: 最终中文输出需要哪些字段？`允许人工执行` 作为用户确认前的资格状态如何判定？另设的 `用户确认状态`、`人工确认买入金额_元` 和 `确认时间` 如何记录？
- `observed_current_value`: Current output paths write model amount, actual amount, score, budget, pause state/reason, purchase-limit flags and NAV-related fields into `results/**`; the current entry path also runs historical backtest and writes several result files. Existing wrappers call `record-dca` after a successful strategy process, which is a ledger write without a separate user-confirmed execution step.
- `recommended_safe_option`: Use one clearly labelled row per fund with these Chinese fields at minimum: `日期`、`基金代码`、`基金名称`、`建议买入金额_元`、`允许人工执行`、`用户确认状态`、`人工确认买入金额_元`、`确认时间`、`阻断原因`、`数据状态`、`净值日期`、`净值可见时间`、`净值口径`、`分红/公司行为语义状态`、`申购平台/销售渠道`、`渠道特定起购额_元`、`渠道特定费率`、`渠道特定限额_元`、`渠道截止时间`、`渠道确认日`、`渠道结算日`、`确认 NAV 口径`、`channel_rule_source_identity`、`channel_rule_effective_datetime`、`channel_rule_available_datetime`、`channel_rule_expiry_datetime`、`source_checksum_or_reference`、`申购状态`、`申购状态有效时间`、`购买起点_元`、`日累计限额_元`、`申购费率及现金口径`、`市场输入最新日期`、`各输入陈旧天数`、`月度预算`、`实际可用现金`、`现金 authority`、`现金 as_of_datetime`、`现金人工确认时间`、`本月已用预算`、`剩余预算`、`基金月度上限`、`基金日上限`、`两基金合计日上限`、`暂停状态`、`暂停/恢复原因`、`持仓/成本/现金确认截至时间`、`数据缺失字段`、`数据来源和校验标识`。 `净值口径`和`确认 NAV 口径`必须明确写 `unit_nav` 或明确的渠道字段；`acc_nav_research_only` 只能用于研究说明，不得写 `adjusted_nav`。
- `available_options`: Confirm the listed minimum field set and the per-fund channel record. `允许人工执行` is a pre-confirmation qualification state, not an order authorization: it may be `是` only when every `execution_critical` choice and input for that fund is complete, including current dividend/corporate-action semantics, actual cash authority/as-of/confirmation time, channel evidence fields, fresh visible data, limits/minimum/fee rules, and no pause or budget exhaustion. Actual cash unknown, stale or less than proposed cash flow forces `建议买入金额=0` and `允许人工执行=否`. Separately set `用户确认状态` to `未确认/已确认/拒绝/过期`; leave `人工确认买入金额_元` and `确认时间` empty until the user confirms the exact fund, date and amount. A real manual execution is eligible only when `允许人工执行=是` and `用户确认状态=已确认` with a finite confirmed amount and confirmation time. Missing `position_aware_only` or `diagnostic_only` inputs block only their corresponding outputs; current dividend/corporate-action inputs are not `historical_backtest_only` until stage-3 code and tests isolate their scoring effects. This flag never authorizes an automatic order.
- `effect_on_daily_amount`: A failed `execution_critical` gate, including actual cash or current dividend/corporate-action semantics, sets `建议买入金额_元=0` and `允许人工执行=否`. Missing holdings, cost basis, position snapshot or diagnostic inputs do not automatically zero the base daily amount; they mark dependent fields unavailable. Before confirmation, `用户确认状态=未确认`, `人工确认买入金额_元` and `确认时间` remain blank.
- `blocking_if_unanswered`: Yes for the output schema and all `execution_critical` choices; no for unselected historical, position-aware or diagnostic dependencies. User confirmation remains a separate required step after qualification.
- `evidence_path`: `docs/project_memory.md:22-35,52-55`; `strategies/daily_strategy.py:1328-1638,2003-2004`; `run_yfd_012922.bat:18-20`; `run_guofu_021842.bat:18-20`

## 4. User Answer Template

The following template intentionally contains only `decision_id` values. The scheduler should collect the answers in the next turn.

```text
PDS-02A-01
PDS-02A-02
PDS-02A-03
PDS-02A-04
PDS-02A-05
PDS-02A-06
PDS-02A-07
PDS-02A-08
PDS-02A-09
PDS-02A-10
PDS-02A-11
PDS-02A-12
PDS-02A-13
```

## 5. Boundary, Omissions And Conflicts

- The frozen facts and the 13 pending decisions are separated above. No required category from the task list is omitted: budget, replenishment, allocation/caps, minimums/rounding, fees, dividends, timing, staleness, missing behavior, purchase-status exceptions, pause/resume/budget exhaustion, holdings authority, and final Chinese output/gate are all represented.
- There is no user-decision conflict in the frozen boundary. The observed `3000`, fixed/dynamic amounts, daily-limit overrides and threshold sets are explicitly marked as observations, so they are not silently promoted to choices.
- There is an implementation conflict that remains intentionally unresolved: both wrappers call `record-dca` after a successful strategy process. That records a ledger entry without the required separate manual confirmation. It is not an automatic broker order, but the current wrapper path must not be treated as satisfying the final `允许人工执行` gate.
- `data/positions/012922_position.csv` contains an observed `t_action= T止盈` while `is_dry_run=True`. This is a local dry-run observation, not an authorized T action and not a user choice; the frozen no-T rule remains intact.
- The current purchase-fetch failure path can continue with `purchase_status=None`, and the current fee default is zero. Those are known code gaps recorded as evidence, not safe contract behavior. The recommended decision-sheet rule is stricter: unknown status, limit or fee yields zero.
- Missing holdings, cost or position snapshot is no longer treated as a universal daily-amount blocker. Current dividend/corporate-action semantics are different: because unit-NAV scoring still consumes affected return, drawdown, momentum and volatility components, missing or untrusted current semantics remain an `execution_critical` blocker until stage-3 code and tests isolate those components.
- No field uses `acc_nav` as `adjusted_nav`; the unresolved adjusted-NAV evidence gap remains disclosed and is not reopened by this sheet.

## 6. Commands And Actual Results

Commands actually executed in this unit included:

```text
git status --short --branch
rg -n -e 'Next mainline' -e 'Stage-1 blocking facts' -e 'Personal daily strategy boundary' -e 'DAILY_STRATEGY_DATA_INCOMPLETE' -e 'No code or data change' -e 'P0 gaps' -e 'Actual current entry path' -e 'Execution integrity gaps' -e 'user-confirmed' docs/project_memory.md
Get-Content -Raw run_yfd_012922.bat
Get-Content -Raw run_guofu_021842.bat
Get-Content -Raw core/config.py
Get-Content -Raw strategies/daily_strategy.py
Get-Content -Raw strategies/ledger.py
Get-Content core/scoring.py | Select-Object -Skip 390 -First 40
Get-Content core/db.py | Select-Object -Skip 0 -First 115
Get-Content core/db.py | Select-Object -Skip 255 -First 190
Get-ChildItem data/positions -File | ForEach-Object { Get-Content $_.FullName -TotalCount 3 }
```

Results relevant to this unit:

- Git branch was `master...origin/master`; before this repair, the worktree had 231 status entries including the already-existing untracked decision sheet, with 230 entries after excluding that path. The non-target baseline status SHA-256 was `ccb531bca82c9abd7d61c3b014e6732758bb47ab417ebf0905b4f94fe10adfd6`.
- The memory search located the accepted stage-1 verdict at `docs/project_memory.md:41,226`, the next mainline at `:107`, and the no-code/data-change authorization boundary at `:281`.
- The wrapper and code reads returned the observed values recorded in sections 2 and 3. No wrapper was executed.
- The `core/scoring.py:399-428` read confirmed that unit NAV directly feeds return, drawdown, momentum, volatility and `fund_nav_score`; this is why current dividend/corporate-action semantics remain `execution_critical`.
- The only write in this execution unit is the specified markdown decision sheet. No strategy code, data file, database, `results/**`, Gate state, commit or push was changed.
- Post-write content check returned 13 decision headings, 13 occurrences of each of the 9 required fields, no missing headings, no trailing whitespace, and an ID-only answer-template check of `True`.

## 7. Skipped Checks And Residual Risk

- Skipped full stage-1 data inventory, network fetches, backtests, optimization, daily strategy execution and ledger recording. This is required by the unit scope; residual risk is that the decision sheet does not establish fresh data readiness.
- Skipped tests because the logical change is documentation-only and no executable content changed. Residual risk is limited to markdown/content interpretation; the 13-field content and requirement reconciliation were reviewed directly.
- Did not call the option popup and did not wait for user answers, as explicitly prohibited. The contract therefore remains pending user decisions even though this decision sheet is ready.
- Existing dirty worktree changes were preserved. Independent scheduler acceptance remains required; the execution agent status is `finalized`, not `accepted`.

## 8. File Write And Git Evidence

- Before repair: `Test-Path docs/personal_daily_strategy_contract_decision_sheet_02a.md` returned `True`; the file SHA-256 was `A9917ECA35B121C5F48E048A97C96E21C051F06A31E3B8DC40AFA5E0EDF4AD6A`; `git status --porcelain=v1` returned 231 entries including the existing `?? docs/personal_daily_strategy_contract_decision_sheet_02a.md`.
- Write operation: `apply_patch` modified exactly `docs/personal_daily_strategy_contract_decision_sheet_02a.md`.
- After repair: `Test-Path docs/personal_daily_strategy_contract_decision_sheet_02a.md` returned `True`; the file SHA-256 was verified different from the pre-repair value; the status line remains `?? docs/personal_daily_strategy_contract_decision_sheet_02a.md`; and the non-target status count/hash remain 230/`ccb531bca82c9abd7d61c3b014e6732758bb47ab417ebf0905b4f94fe10adfd6`.
- Final acceptance is not claimed here; the scheduler must independently verify scope, evidence, skipped checks and the final diff.
