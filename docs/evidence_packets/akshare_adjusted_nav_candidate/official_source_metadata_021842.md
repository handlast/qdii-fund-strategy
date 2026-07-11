# 021842 Official-Source Metadata Discovery

## 1. Discovery Status And Boundary

```text
authorization_id: AA-20260711-OFFICIAL-DISCOVERY-01
scope: official_source_metadata_discovery_only
pilot_share_class: 021842
parent_fund_code: 006373
evidence_received: no
evidence_complete: no
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
source_approval_status: not_approved
adjusted_nav_source_approved: false
```

本文档仅记录允许来源公开页面上已核实的元数据。它不是网页或 PDF
内容副本，不是 evidence intake、evidence packet、manifest、source
approval 或 adjusted NAV approval。本次未下载或留存网页/PDF，未调用
历史净值或公司行动接口，未收集净值明细，也未验证任何页面或
文件内容的完整性、真实性或适用于回测的充分性。

## 2. Official Identity And Classification Mapping

国海富兰克林基金详情页与中国证监会资本市场统一信息披露平台母基金
页共同支持以下关系：

```text
share_class_code: 021842
official_share_class_name: 国富全球科技互联混合（QDII）人民币C
parent_fund_name: 富兰克林国海全球科技互联混合型证券投资基金（QDII）
parent_fund_code: 006373
csrc_fund_id: 5717
csrc_report_type: FB040
csrc_classification_code: 2030-1040
fund_type_label: QDII
share_class_label: 人民币C
share_class_inception_date: 2024-07-25
```

中国证监会平台以母基金代码 `006373` 建档，其母基金详情页将
`021842` 列为人民币 C 类，并把该份额对应到 `classification=2030-1040`。
先前的只读发现中，直接以 `021842` 作为平台母基金查询代码未返回基金
档案，而 `006373` 返回 `fundId=5717`。因此该映射只能按官方页面记录，
不得将 `021842` 的规则外推为其他基金的通用代码映射算法。

## 3. Official Page And Directory Metadata

### 3.1 Share-Class Fund Detail

```text
page_title: 基金详情-国海富兰克林基金
publication_date: not_applicable_current_dynamic_page
official_url: https://www.ftsfund.com/qxjj/jjxq/021842
linked_pdf_url: none
classification: official_fund_detail
applicability_level: share_class_and_parent_fund_identity
```

该页将 `021842` 标识为“国富全球科技互联混合（QDII）人民币C”，并公开
成立日 `2024-07-25`、母基金全称、管理人、境内和境外托管人、信息披露
与分红记录栏目。本条只建立当前官方产品身份和公开发现入口，不建立
历史净值完整性、首次可见时间或权威无事件结论。

### 3.2 Share-Class Disclosure Directory

```text
page_title: 021842 基金详情页“信息披露”列表片段
publication_date: dynamic_listing
official_url: https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=1
linked_pdf_url: multiple; selected links recorded in section 4
classification: fund_company_share_class_disclosure_directory
applicability_level: share_class_and_parent_fund
```

先前授权范围内的只读发现显示，该列表可用 `page=N` 分页，当时展示共
9 页。同一官网的母基金 A 类入口
`https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=006373&page=1`
当时展示共 27 页。这一计数仅用于描述发现目录的当时规模，不是完整性
证据，也不授权批量扩展到其他基金。

### 3.3 Share-Class Distribution Directory

```text
page_title: 021842 基金详情页“分红记录”列表片段
publication_date: dynamic_listing
official_url: https://www.ftsfund.com/qxjj/jjxq/jjfhload?fundCode=021842&page=1&rows=20
linked_pdf_url: none
classification: fund_company_distribution_directory
applicability_level: share_class_event_discovery
```

先前授权范围内的只读发现中，该当前列表显示“暂无数据”。本文档仅记录
该公开入口和先前观察到的列表状态；本次未重新调用该公司行动接口。
“暂无数据”不是带有固定历史范围、版本和权威语义的 no-event 证明，
不得用来断言历史上没有分红、拆分、转换或其他公司行动。

### 3.4 CSRC Public-Fund Disclosure Platform

```text
page_title: 公募基金-资本市场统一信息披露平台
publication_date: not_stated
official_url: http://eid.csrc.gov.cn/fund/disclose/index.html
linked_pdf_url: none
classification: regulator_disclosure_directory
applicability_level: data_source
```

该中国证监会平台公开提供“净值信息”“公告信息”“主体信息”等入口。
平台入口本身不等于具体材料已接收、历史完整性已验证或数据使用权已
取得。

### 3.5 CSRC Parent-Fund Detail And Share Classification

```text
page_title: 公募基金-资本市场统一信息披露平台
displayed_fund_title: 国富全球科技互联混合(QDII)(006373)
publication_date: not_applicable_current_dynamic_page
official_url: http://eid.csrc.gov.cn/fund/disclose/fund_detail.do?fundId=5717
linked_pdf_url: multiple dynamic disclosure links; not retained here
classification: regulator_parent_fund_detail
applicability_level: parent_fund_and_share_class_mapping
```

该页面明确列出母基金代码 `006373`、合同生效日 `2018-11-20`、管理人
国海富兰克林基金管理有限公司，以及人民币 C 类 `021842` 对应的
`classification=2030-1040`。

先前只读发现还观察到该分类的历史净值列表当时显示 24 页、473 条。
本文档仅记录该页面计数作为发现规模；本次未调用历史净值接口，不记录
任何净值行、不验证日期连续性，也不将计数解释为完整性或可回测证据。

## 4. Official Document-Link Metadata

以下各项只记录国海富兰克林官网信息披露列表暴露的标题、列表日期和
PDF 链接。PDF 未下载、未哈希、未解析。`publication_date` 仅是官网列表展示
日期，不是已证明的 `first_visible_datetime`。

### 4.1 C-Class Establishment And Legal-Document Amendment Notice

```text
page_title: 021842 基金详情页“信息披露”列表片段
document_title: 国海富兰克林基金管理有限公司关于旗下富兰克林国海全球科技互联混合型证券投资基金（QDII）增设C类基金份额并修改法律文件的公告
publication_date: 2024-07-19
official_url: https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=9
pdf_url: https://www.ftsfund.com/ftp/upload/file/202407/18/93cGUnMnxPwzzwxO.pdf
classification: share_class_establishment_and_legal_document_amendment
applicability_level: share_class_event_and_parent_fund
```

该标题明确建立 C 类增设事件和母基金法律文件修改的关系。由于未读取
PDF 正文，本文档不记录生效条款、初始份额净值、费率或转换规则。

### 4.2 C-Class Initial Product Summary

```text
page_title: 021842 基金详情页“信息披露”列表片段
document_title: 富兰克林国海全球科技互联混合型证券投资基金（QDII）（国富全球科技互联混合（QDII）人民币C类份额）基金产品资料概要更新
publication_date: 2024-07-19
official_url: https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=8
pdf_url: https://www.ftsfund.com/ftp/upload/file/202407/18/Pi4tnvpybPYTrJJH.pdf
classification: 基金产品资料概要
applicability_level: share_class
```

### 4.3 Current Observed C-Class Product Summary

```text
page_title: 021842 基金详情页“信息披露”列表片段
document_title: 富兰克林国海全球科技互联混合型证券投资基金（QDII）（国富全球科技互联混合（QDII）人民币C类份额）基金产品资料概要更新
publication_date: 2025-09-17
official_url: https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=4
pdf_url: https://www.ftsfund.com/ftp/upload/file/202509/16/sGmkr5wc8XDZB6KD.pdf
classification: 基金产品资料概要
applicability_level: share_class
```

“Current Observed”仅表示本次元数据发现中观察到的较新版本，不证明它在所有
后续时点都是最新或有效版本。

### 4.4 Current Observed Parent-Fund Contract

```text
page_title: 021842 基金详情页“信息披露”列表片段
document_title: 富兰克林国海全球科技互联混合型证券投资基金（QDII）基金合同
publication_date: 2026-06-26
official_url: https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=1
pdf_url: https://www.ftsfund.com/ftp/upload/file/202606/26/IL795A2HJHkSw8pX.pdf
classification: 基金合同
applicability_level: parent_fund
```

该材料按标题适用于母基金，不应为同一母基金下每个份额类别重复认证。

### 4.5 Current Observed Updated Prospectus

```text
page_title: 021842 基金详情页“信息披露”列表片段
document_title: 富兰克林国海全球科技互联混合型证券投资基金（QDII）更新招募说明书（2026年1号）
publication_date: 2026-06-30
official_url: https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=1
pdf_url: https://www.ftsfund.com/ftp/upload/file/202606/29/cfZ8MdXNXnVfsTKd.pdf
classification: 招募说明书
applicability_level: parent_fund
```

该材料按标题适用于母基金。它可能包含估值、收益分配、外汇和信息披露条款，
但本次没有读取 PDF 正文，因此不得由文件类型反推这些条款已被证明。

### 4.6 Parent-Fund Custody Agreement At C-Class Establishment

```text
page_title: 021842 基金详情页“信息披露”列表片段
document_title: 富兰克林国海全球科技互联混合型证券投资基金（QDII）托管协议
publication_date: 2024-07-19
official_url: https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=9
pdf_url: https://www.ftsfund.com/ftp/upload/file/202407/18/1PmdDSOx1tIfAW8b.pdf
classification: 托管协议
applicability_level: parent_fund
```

### 4.7 Fund-Company Annual QDII Holiday Notice

```text
page_title: 021842 基金详情页“信息披露”列表片段
document_title: 国海富兰克林基金管理有限公司关于旗下部分基金于2026年境外主要市场节假日暂停基金交易业务的公告
publication_date: 2026-01-15
official_url: https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=2
pdf_url: https://www.ftsfund.com/ftp/upload/file/202601/14/5P1oxvXBzaPXK6TJ.pdf
classification: fund_company_qdii_trading_calendar_notice
applicability_level: fund_company_annual_and_listed_funds
```

该材料的可复用范围限于标题所指年度和公告所列基金。未读取 PDF 正文，
因此本文档不断言 `021842` 已被列入，也不把该公告当作所有历史年度的日历证明。

## 5. Evidence-Layer Reuse Assessment

| 层级 | 本次已核实元数据 | 可复用范围 | 不得推定 |
| --- | --- | --- | --- |
| 数据源级 | 中国证监会公募基金披露平台入口和母基金详情页 | 监管披露入口可一次登记；不按每个份额重复 | 自动化留存权、字段字典、历史可见性或完整性 |
| 基金公司级 | 国海富兰克林官网、披露分页入口和年度 QDII 节假日公告链接 | 官网发现路径可为该公司旗下基金复用；年度公告须按年度和所列基金版本化 | 全量完整性、稳定公开 API、批量抓取或再分发许可 |
| 母基金级 | `006373` 基金合同、招募说明书和托管协议链接 | 同一母基金下份额类别共享；按文件版本维护 | PDF 正文条款已核实、文件字节已固定 |
| 份额级 | `021842` 详情页、C 类增设公告和 C 类产品资料概要链接 | 仅用于该精确份额身份和份额级材料发现 | A 类、美元份额或其他份额可直接等价复用 |
| 事件级 | `2024-07-19` C 类增设事件的公告链接；分红记录入口 | 经后续正文验证后仅适用于对应事件和受影响份额 | 无分红、无拆分、无转换或事件清单完整 |

## 6. Automation And Scale Boundary

官网披露列表暴露了按 `fundCode` 和 `page` 发现链接元数据的规律，因此
对固定授权代码的元数据目录化具有可自动化基础。但这不是批量全基金
授权，也不建立自动下载、留存或再分发权。

中国证监会平台的 `021842` 发现依赖 `006373 -> fundId=5717 ->
classification=2030-1040` 映射。若将来扩展到更多份额，每个“份额代码 ->
母基金代码 -> 分类码”关系仍必须由允许的官方页面建立，不得用相邻代码、
基金名称相似度或第三方对照表推断。

## 7. Critical Gaps And Uncertainties

1. 未取得明确允许自动化批量抓取、长期本地留存、再处理或再分发的许可条款；
   公开披露不等于这些权利已被授予。
2. 中国证监会官网法律声明页
   `http://www.csrc.gov.cn/csrc/c100227/c1362477/content.shtml` 声明网站信息版权
   归中国证监会所有，未经许可不得更改、销售或租赁。该声明未明确给予
   本项目自动化采集或长期本地留存权。
3. 官网列表日期、PDF URL 目录日期、当前页面和发现时间都不能证明历史
   `first_visible_datetime`。
4. 未取得官方、版本化的单位净值、累计净值或 adjusted/total-return NAV 字段
   字典，也未取得修订、撤回和更正语义。
5. 本次未调用历史净值或公司行动接口，未建立从 C 类成立日到共同截止日的
   净值或事件清单。先前观察到的页数、记录数和“暂无数据”都不是完整性
   或 authoritative no-event 证明。
6. 未读取 PDF 正文，因而未核实净值估值日、公布延迟、时区、汇率来源、换汇
   顺序、收益分配、拆分或份额转换规则。
7. 未对官网披露列表和中国证监会平台中的每个文件进行逐条双向交叉核验；
   当前仅建立了份额/母基金/分类映射和选定文件链接元数据。
8. 未下载、哈希或保存任何源内容，因此链接目标的字节身份、长期可访问性和
   后续变更均未固定。

## 8. Preserved Formal State

```text
assembly_authorized: true
assembly_authorization_scope: official_source_metadata_discovery_only
packet_creation_authorized: false
normalization_authorized: false
candidate_output_authorized: false
probe_authorized: false
source_approval_authorized: false
gate_unlock_authorized: false
evidence_received: no
evidence_complete: no
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible: false
source_approval_status: not_approved
adjusted_nav_source_approved: false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
gate_unlock: false
```

(End of metadata discovery record)
