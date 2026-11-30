# 政策研究本地持久化

政策因子研究现在分为两层：`tmp` 是一次运行的工作目录，
`data/research/persistent_store` 是可复用的本地研究库。

持久化库由 `core/local_research_store.py` 管理：

- `objects/` 按原始字节的 SHA-256 内容寻址，同一文件只保存一份；
- `catalog.sqlite3` 保存来源、版本、轮次、字段、时间范围、解析版本和依赖；
- `research_views` 保存不可变派生视图的路径与哈希；
- 新内容生成新 observation/view，不覆盖旧内容；同内容重复导入是幂等的；
- `verify()` 校验对象和视图的存在、字节数与 SHA-256，持久化不会改变
  `research_only`、`production_allowed` 或 Gate 状态。

首次导入已有本地产物：

```powershell
rtk python scripts\persist_policy_research.py
```

该命令只导入已有政策面板、派生层、研究产物和 90 个本地行业行情文件，
不联网、不调用 LLM。重复执行不会重新写入相同对象。

之后直接运行：

```powershell
rtk python scripts\build_policy_event_factor_panel.py
rtk python scripts\research_policy_factor.py
```

如果需要查看政策因子如何落到基金，但尚无历史持仓 as-of 证据，可运行静态代理层：

```powershell
rtk python scripts\research_policy_fund_applicability.py
```

它只生成基金-行业关系和基金日期候选值；同一基金多行业采用等权平均，空行业池保持
`unknown`，输出明确带有 `historical_membership_available=false`，不能进入历史回测。

若只做基金收益关联诊断，可运行：

```powershell
rtk python scripts\research_policy_fund_returns.py
```

该车道固定读取同一 `nav` 列，绝不在 `unit_nav`/`acc_nav` 之间回退或填充；结果标为
`legacy_nav_unverified_research_only`，只用于发现问题，不是正式总回报回测。

如果要在不重跑 LLM 的前提下合并已有 v7/v8 研究 lane：

```powershell
rtk python scripts\prepare_policy_factor_union.py
rtk python scripts\build_policy_event_factor_panel.py
rtk python scripts\research_policy_factor.py
rtk python scripts\persist_policy_research.py `
  --panel-dir <panel-output-dir> `
  --research-dir <research-output-dir> `
  --clean tmp\policy_factor_union_20260830_r01\clean_records.jsonl `
  --normalization tmp\policy_factor_union_20260830_r01\normalization.target_only.v2.jsonl `
  --mapping tmp\policy_factor_union_20260830_r01\mapping_candidates.target_only.jsonl `
  --derived tmp\policy_factor_union_20260830_r01\derived_features.v5.jsonl `
  --union-dir tmp\policy_factor_union_20260830_r01
```

要准备后续扩样但暂不调用 LLM：

```powershell
rtk python scripts\prepare_policy_factor_expansion.py
```

## 完全离线复用

要确认一次采集后不再依赖 `tmp` 或网络，运行研究入口时加 `--offline`：

```powershell
rtk python scripts\build_policy_event_factor_panel.py --offline --dataset-id policy_factor_union_20260830_r01
rtk python scripts\research_policy_factor.py --offline --dataset-id policy_factor_union_20260830_r01
rtk python scripts\research_policy_fund_applicability.py --offline --dataset-id policy_factor_union_20260830_r01
rtk python scripts\research_policy_fund_returns.py --offline --dataset-id policy_factor_union_20260830_r01
```

这些命令只从 `data/research/persistent_store` 解析完整输入集；缺少任一
必需 view、原始对象损坏或同源行情/NAV 输入来自不同 acquisition round 时直接失败，
不会静默回退到 `tmp`。输出仍是 `tmp` 下的可重建工作产物；若要把本次
输出变成下一次可复用的输入，先运行研究，再用：

```powershell
rtk python scripts\persist_policy_research.py --panel-dir <panel-dir> --research-dir <research-dir> --clean <clean> --normalization <normalization> --mapping <mapping> --derived <derived> --union-dir <union-dir> --dataset-id <dataset-id>
```

归档到 store。归档后可以删除对应 `tmp` 工作目录，下一次用上述
`--offline` 命令从指定 dataset 的持久化 view 重建研究输出；不需要重新获取原始数据。
同一来源的行业行情或 NAV 输入组必须来自同一 acquisition round；政策 union
输入由 dataset ID 和精确 view 集合绑定，允许 v7/v8 等独立来源 round 共同组成
一个明确 union。增量刷新会生成新 round，旧 round 保留用于复核，且所有结果
继续保持 `research_only=true`。

申万一级历史行情只作为独立比较车道使用。已有的申万 `index_hist_sw`
快照可在不联网的情况下重放：

```powershell
rtk python scripts\research_policy_sw_comparison.py `
  --industry-store-root D:\tmp\policy_sw_history_20260831_r01 `
  --industry-dataset-id policy_sw_history_20260831_r01 `
  --factor-store-root data\research\persistent_store `
  --factor-dataset-id policy_factor_union_scope_20260831_v4 `
  --output-dir D:\tmp\policy_sw_comparison_20260831_r01
```

该车道只使用事件声明的、无歧义的申万一级名称，输出标记为
`comparison_only=true`、`network_calls=0`；它不替换 881xxx 主行情、不将
申万一级名称视为正式目标映射，也不改变因子 Gate。混合交易日历会裁剪到
共同完整日期，禁止前向填充。

如果政策信号需要按慢变量观察，可在上述两个持久化数据集之上做月末滚动对照：

```powershell
rtk python scripts\research_policy_monthly_factor.py `
  --industry-store-root D:\tmp\policy_sw_history_20260831_r01 `
  --industry-dataset-id policy_sw_history_20260831_r01 `
  --factor-store-root data\research\persistent_store `
  --factor-dataset-id policy_factor_union_scope_20260831_v4 `
  --output-dir D:\tmp\policy_monthly_factor_20260831_r01 `
  --lookback-months 12 --min-active 5 --min-periods 12
```

该车道在信号月末收盘形成滚动政策强度，收益从该月末到后续月末计算，
输出 1/3/6 月截面 IC、非重叠窗口和 60/20/20 描述切分。它是
`comparison_only=true` 的研究对照；独立窗口或 OOS 期数不足时必须保留
阻塞状态，不能用全样本 IC 替代。

若要补齐主 THS 政策映射代码的早期行情，可使用已知同花顺历史接口的有界脚本：

```powershell
rtk python scripts\harvest_industry_ths_history.py `
  --output-root D:\tmp\ths_industry_history_20260831_r01
rtk python scripts\harvest_industry_ths_history.py `
  --output-root D:\tmp\ths_industry_history_20260831_r01 --offline
rtk python scripts\prepare_ths_extended_research.py `
  --new-root D:\tmp\ths_industry_history_20260831_r01 `
  --factor-store-root data\research\persistent_store `
  --factor-dataset-id policy_factor_union_scope_20260831_v4 `
  --output-root D:\tmp\ths_industry_extended_20260831_r01
```

该脚本固定采集 16 个已映射代码的 2021/2022 年份，原始 JS 按 hash 保存，
`--offline` 只读缓存；扩展目录由旧持久化视图和新 round 拼接而成，遇到重叠冲突
或日历不一致直接失败。扩展目录仍是 research-only 临时输入，不得复制进
`data/**` 或视为来源批准。

事件日冲击之外，脚本还支持独立的 `--signal-mode trailing_decay` 对照，
并用 `--decay-window`/`--decay-half-life` 固定参数。该对照必须使用独立
dataset ID；本轮 10/5、20/10、60/20、120/30 网格虽提高了有效截面期数，
但严格要求至少 5 个 active 行业后，20 日非重叠有效期仍不足 12 个，
已归档为研究对照，不能替换主 lane 或注册因子。截面 IC 不把未暴露行业
的零值填充当作有效 active 样本。

## 官方源快照归档

已有官方页面快照可直接归档，不需要再次抓取：

```powershell
rtk python scripts\persist_official_policy_snapshots.py `
  --manifest data\raw\policy\official\official_snapshots.v1.jsonl `
  --dataset-id official_policy_snapshots_20260830_r01
```

五年 frozen 批次同样单独归档，v8 的 500 条结果应使用它对应的 manifest：

```powershell
rtk python scripts\persist_official_policy_snapshots.py `
  --manifest tmp\policy_5y_backfill_20260827_r01\frozen\policy_5y_snapshots.v1.jsonl `
  --dataset-id official_policy_5y_snapshots_20260830_r01
```

归档器按 `source_id` 建立独立 round，校验 manifest 中的文件路径、字节数和
SHA-256，并保存原始 response、请求元数据和 research-only view。重复执行
会复用 closed round，不会重新写 observation，也不会下载或调用 LLM。
快照仍不是来源审批或历史可见性证明；基金持仓接口的季度字段也不能替代
官方报告的 publication/availability 时间。

union 同时包含普通 v7 和五年 v8 记录时，时间戳审计必须联合两个已归档
快照 dataset，不能只选其中一个：

```powershell
rtk python scripts\audit_policy_signal_timestamps.py `
  --records-store-root data\research\persistent_store `
  --records-dataset-id policy_factor_union_scope_20260831_v4 `
  --snapshot-store-root data\research\persistent_store `
  --snapshot-dataset-id official_policy_snapshots_20260830_r01 `
  --snapshot-dataset-id official_policy_5y_snapshots_20260830_r01 `
  --output-dir D:\tmp\policy_signal_timestamp_audit_20260831_merged_cli
```

联合审计只解决 snapshot 对齐，不把页面发布日期提升为历史可获得时间；
页面没有发布日期的记录和 retrospective snapshot 仍必须保持 unknown。

当前清单是 448 篇未处理候选，已固定 provider/model/prompt 和快照哈希；该命令仅生成
`preparation_only` manifest。真正的 LLM 增量必须在启动前单独确认范围、成本、输出目录和风险，
并以 append-only 方式写入新结果。

当输入哈希变化时，面板和研究脚本会自动生成带输入指纹的新工作目录；显式复用旧目录
则拒绝覆盖，避免不同语料的结果混在一起。

两个脚本默认优先读取持久化视图；只有持久化库不存在或没有完整行业行情视图时，
才回退到原有本地路径。`research_policy_factor.py` 的 `--events` 和
`--industry-dir` 仍可显式指定输入，便于复核历史版本。

持久化库只解决“保存和复用什么”的问题，不代表来源获批、历史可见时间已证明、
收益口径已获批或因子具备 Alpha。当前政策结果仍是 post-hoc research-only，
不得注册、回测生产策略或解锁 Gate。
