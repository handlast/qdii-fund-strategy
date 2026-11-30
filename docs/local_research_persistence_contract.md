# 本地研究数据持久化契约

版本：`local-research-store-v1`  
状态：研究基础设施规范；不构成 source approval、正式回测许可或 Gate 解锁。

## 目标

把一次本地数据库/API/Excel 导出采集变成可复用的研究资产：

- 原始字节只写入一次，按 SHA-256 内容寻址，禁止覆盖；
- 采集轮次、目标范围、查询方式、字段字典、许可证和哈希可追溯；
- 新研究窗口优先复用既有对象和字段事实，只采集缺失的时间范围或字段；
- 新解析器可以离线重跑，不因为新增字段重新下载原始数据；
- 修订和冲突追加记录，不静默覆盖旧结果；
- 所有本地持久化默认 `research_only=true`、`gate_unlock=false`、
  `production_allowed=false`。

## 存储分层

默认根目录为 `data/research/persistent_store/`，也可通过环境变量
`FINANCE_RESEARCH_STORE` 指向仓库外的本地磁盘。大体量原始数据推荐放在仓库外；
目录结构固定为：

```text
persistent_store/
  catalog.sqlite3              # 元数据、观察、字段事实、研究视图索引
  catalog.sqlite3-wal          # SQLite 运行时文件，与 catalog 一起保留
  objects/ab/<sha256>.blob     # 不可变原始响应/导出文件
  views/<view_id>/...          # 可选的派生研究视图
```

`tmp/` 只允许放抓取过程、解析中间物、日志和可删除副本。一个文件进入研究结论前，
必须先在持久化库中登记原始对象、采集轮次和字段事实；仅存在于 `tmp/` 的文件不算
研究事实源。

## 四类记录

### 1. Acquisition round

每次固定范围的采集都建立一个不可变 `round_id`，至少记录：

| 字段 | 要求 |
| --- | --- |
| `source_id` | 稳定的供应商/接口/文件族标识，不用文件名代替 |
| `source_version` | 数据库版本、接口版本、发布日期或导出批次 |
| `provider` | 法律主体或供应商名称 |
| `retrieval_method` | `api`、`database_export`、`excel_export`、`official_get` 等 |
| `authorization_ref` | 本地研究授权/合同/任务编号；不保存密钥 |
| `license_status/locator` | `verified`、`unknown`、`restricted` 等及条款定位 |
| `scope` | 基金/股票/行业代码、日期范围、as-of、分页/分区范围 |
| `field_schema` | 原始字段名、类型、单位、币种、时区、日期语义、空值规则 |
| `manifest_hash` | 对以上固定内容的规范化 SHA-256 |

轮次关闭后，不能修改范围、字段定义或来源身份。需要修订时新建轮次，并在比较记录
中引用旧轮次。

### 2. Acquisition attempt

每次请求或本地导出尝试都记 `entity_type/entity_key`、请求指纹、序号、状态、端点/方法
和错误信息。凭据、Cookie、token、完整响应头不得写入。失败尝试不能制造字段覆盖。

### 3. Observation and raw object

成功观察必须绑定：

- `entity_type/entity_key`；
- `window_start/window_end` 和必要的 `as_of`；
- 原始字段集合 `field_set`；
- 无凭据的端点/文件定位、方法、HTTP 状态（如适用）、获取时间；
- 原始字节的 `raw_sha256`。

原始对象写入 `objects/<hash[:2]>/<hash>.blob`。相同字节跨轮次复用同一个对象；
相同目标的新版本或冲突响应必须产生新的 observation，不能覆盖旧对象。

状态只表示采集事实：`success`、`http_error`、`transport_error`、`blocked`、
`parse_error`。`success` 没有原始对象时必须拒绝。

### 4. Field fact and research view

字段事实使用长表记录 `field_name/value/parser_id/parser_version/locator`。字段名新增
不需要改宽表 schema；同一原始对象换解析器只新增 fact。`semantic_status` 不能用来
绕过 `UNKNOWN`，只在有明确字段语义时标为可用。

研究窗口是派生视图，登记选择器、输入 observation ID 集合指纹、字段集合、代码版本、
输出路径和输出哈希。视图可以重建；它不是新的数据源，也不能反向修改原始对象。

## Excel、数据库接口和文件导出的统一规则

### Excel 窗口

独立 Excel 窗口、截图或手工整理表不是来源。若 Excel 是 Wind/Choice/iFinD 等客户端，
来源身份应记录底层供应商和产品，而不是 `Excel`。

可持久化的是原始 `.xlsx/.xls/.csv` 导出字节，连同工作簿/工作表、筛选条件、查询字段、
导出时间、供应商版本、授权条款和文件哈希。以后新增字段时先离线解析同一个导出；只有
导出中不存在该字段，才向底层数据库发起字段增量导出。

### 数据库/API

必须保留脱敏后的查询指纹、接口/表/视图标识、参数范围、分页/游标、字段字典、版本和
原始结果。API key、密码和登录态永不进入 catalog 或对象文件。相同 `source_id +
source_version + entity + window + field_set` 已有成功对象时，禁止无理由全量重取。

## 多源与多轮策略

多源是为了交叉验证、补充字段和覆盖缺口，不是为了把不同来源的数值拼成一条“看起来更
完整”的序列。每个来源必须有独立的 `source_id/source_version`、原始对象、字段事实和
许可证状态；同一 `(entity, date, field)` 的冲突进入比较/冲突记录，不能静默取平均或用
文件名决定优先级。只有经过独立复核明确指定的来源，才能成为某一研究字段的候选主来源。

当前分层固定为：

1. **AKShare/Eastmoney 研究采集层：** 作为第一层覆盖基线和比较源。项目锁定的 AKShare
   文档快照显示，`fund_open_fund_info_em` 的单位/累计净值接口一次返回当前全部历史，
   `fund_portfolio_hold_em` 可按基金和年份返回季度持仓，`fund_fh_em`/`fund_cf_em` 可提供
   分红/拆分线索。它们应直接写入持久化库，但不能证明官方身份、历史可见时间、完整事件
   覆盖、`adjusted_nav` 语义或 source approval；`acc_nav` 仍不能改名为 `adjusted_nav`。
2. **官方管理人/监管层：** 历史基金池、披露发布时间/可用时间、生命周期和有效股票—行业
   映射的主证据；但不把逐只基金官网页面当作默认的全量采集路径。优先寻找监管/管理人
   的批量、按报告期或可下载结构化入口；官网单页只作为代表性身份/语义锚点和争议记录。
   它与 NAV 供应商是不同事实域，不能用 NAV 接口替代。
3. **持牌数据库/API/原始导出候选层：** 回测 NAV 的优先候选。只有当供应商字段字典明确
   说明复权/总回报含义，并同时提供版本、授权条款、时间语义和冻结覆盖，才可进入后续
   source review；Excel 只是该来源的客户端或导出载体。
4. **独立比较层：** 其他 API 或本地导出只用于发现差异、验证字段和定位缺口，不得以多数
   投票、平均值或“有数据”自动生成获批字段。

每个来源按独立 immutable round 推进：先做少量代表性目标和 route-family 试验，确认有真实
字段/覆盖增益后再扩展固定队列；同一来源的新字段优先离线解析既有 raw object，新日期只
补未覆盖范围。新供应商或供应商版本必须新建 round，与旧 round 做差异比较，不重写旧对象。

因此历史基金池不采用“100 只基金 × 多个季度逐页手工闭环”的启动方式。首轮只冻结一个
小样本和少量报告期，验证是否存在可复用的批量结构化入口；批量源负责覆盖，官方单页负责
锚点/争议核验，无法证明发布时间、可见时间或映射有效区间的记录保持 `unknown_scope`。
如果批量入口不能带来可审计增益，就停止扩样，不用页面数量制造进度。

AKShare 文档依据：`.agents/skills/akshare/references/docs/data/fund/fund_public.md.txt`
（快照时间 `2026-08-06`，该页面 SHA-256 为
`d735ad7dcf3946d5226c48137e3d8db371e8d7bb6e043c83e4353ea3aeba33ba`）。该文档是接口说明，
不是实时数据、官方证据或许可证证明。

### `unit_nav`、`acc_nav`、`adjusted_nav`

持久化不等于语义通过。三者必须分开存储和标记：`acc_nav` 不能改名为 `adjusted_nav`；
只有供应商明确给出复权/总回报语义、公式或事件处理，且通过独立证据审查，才可进入
`adjusted_nav` 候选字段。当前项目 Gate 仍保持关闭。

## 增量获取算法

新窗口或新字段到来时按以下顺序：

1. 用相同 `source_id/source_version/entity_type/entity_key` 查成功 observation；
2. 判断已有时间区间是否覆盖新窗口，并计算 `missing_fields`；
3. 若原始对象已有字段但没有当前解析结果，只新增 parser/fact，禁止重新请求；
4. 若只缺字段，在原时间范围内发起字段增量请求/导出；
5. 若只缺日期区间，发起最小日期增量请求/导出；
6. 同时缺字段和日期时，只请求交集缺口，保留查询指纹；
7. 若供应商版本改变，建立新轮次并做 immutable round comparison，不覆盖旧轮次；
8. 重新物化研究视图并登记输入哈希、代码版本和输出哈希。

“查不到”不是“无数据”：缺字段、缺日期、权限阻断、分页未闭合、语义未知和数据冲突
必须分别记录，不能用空值、前值、插值或零填充伪造覆盖。

## 研究准入检查

一个轮次在进入任何研究视图前必须满足：

1. manifest 完整且哈希可复核；
2. 每个目标有成功观察或明确失败/阻断记录；
3. 每个成功观察的原始对象存在且 SHA-256/字节数一致；
4. 字段事实带解析器版本、定位和语义状态；
5. 日期、单位、币种、时区、as-of 和修订规则明确；
6. 覆盖缺口显式保留，未完成范围不被标为 complete；
7. 研究视图可以仅凭 catalog、对象哈希和代码版本重建；
8. `verify()` 无错误，且无任何权限字段被提升。

持久化库只证明“我们保存了什么以及如何保存”，不证明来源获批、数据可再分发、收益
可信或存在 Alpha。source approval 仍需独立证据包和独立复核。

## 实现入口

标准库实现位于 `core/local_research_store.py`。采集适配器应调用：

```python
from core.local_research_store import LocalResearchStore

store = LocalResearchStore()
store.register_round(
    "vendor-2026-08-r01",
    source_id="vendor_api",
    source_version="2026-08",
    provider="Example Provider",
    retrieval_method="api",
    authorization_ref="research-task-id",
    license_status="unknown",
    scope={"fund_codes": ["000001"], "date_range": ["2023-01-01", "2026-08-30"]},
    field_schema={"date": {"type": "date"}, "unit_nav": {"type": "number"}},
)
observation = store.record_observation(
    "vendor-2026-08-r01",
    entity_type="fund_nav",
    entity_key="000001",
    field_set=("date", "unit_nav"),
    window_start="2023-01-01",
    window_end="2026-08-30",
    status="success",
    body=raw_bytes,
)
missing = store.missing_fields(
    ("date", "unit_nav", "publisher"),
    source_id="vendor_api",
    source_version="2026-08",
    entity_type="fund_nav",
    entity_key="000001",
    window_start="2023-01-01",
    window_end="2026-08-30",
)
```

已有 `tmp` 产物不得自动视为持久化资产；只有能补齐来源、范围、字段和哈希的对象才能
导入本库。历史基金池、NAV、政策和行情可以共用该存储契约，但各自的语义、许可证和
研究视图必须保持独立。
