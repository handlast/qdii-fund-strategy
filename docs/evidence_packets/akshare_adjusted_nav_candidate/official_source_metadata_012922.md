# 012922 Official-Source Metadata Discovery

## 1. Discovery Status And Boundary

```text
authorization_id: AA-20260711-OFFICIAL-DISCOVERY-01
scope: official_source_metadata_discovery_only
pilot_share_class: 012922
evidence_received: no
evidence_complete: no
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
source_approval_status: not_approved
adjusted_nav_source_approved: false
```

本文档仅记录允许来源公开页面上已经核实的元数据。它不是网页或 PDF
内容副本，不是 evidence intake、evidence packet、manifest、source
approval 或 adjusted NAV approval。本文档未下载或留存网页/PDF，未调用
历史净值或公司行动接口，也未验证任何页面或文件内容的完整性、真实性或
适用于回测的充分性。

## 2. Official Identity Mapping

允许来源中的易方达基金详情页和法律文件标题共同支持以下文本关系：

```text
share_class_code: 012922
official_share_class_name: 易方达全球成长精选混合（QDII）C(人民币份额)
parent_fund_name: 易方达全球成长精选混合型证券投资基金（QDII）
parent_fund_code: not_established
classification_code: not_established
fund_type_label: 混合型
share_class_label: C(人民币份额)
```

`parent_fund_code` 和 `classification_code` 没有在本次已核实的允许来源
元数据中得到明确、无歧义的建立，因此不得从相邻份额代码、页面结构或第三
方资料推断。母基金名称与份额关系仅按官方页面和文件标题中的文字记录。

## 3. Official Page Metadata

### 3.1 Share-Class Fund Detail

```text
page_title: 基金详情页 - 易方达基金管理有限公司
publication_date: not_applicable_current_dynamic_page
official_url: https://www.efunds.com.cn/fund/012922.shtml
linked_pdf_url: none
classification: official_fund_detail
applicability_level: share_class_and_parent_fund_identity
```

该页将 `012922` 标识为“易方达全球成长精选混合（QDII）C(人民币
份额)”，显示成立日 `2022-01-11`、基金类型“混合型”、基金管理人
“易方达基金管理有限公司”和基金托管人“宁波银行股份有限公司”。页面还
公开列出“基金净值”“基金分红”“产品公告”和法律文件分类入口。

本条仅建立当前官方产品身份和公开入口，不建立历史净值字段语义、历史发布
时间、分红完整性或 authoritative no-event 结论。

### 3.2 Fund-Company Disclosure Directory

```text
page_title: 信息披露-易方达基金管理有限公司
publication_date: not_stated
official_url: https://www.efunds.com.cn/lm/xxpl/?innercode=006169000001000003
linked_pdf_url: none
classification: fund_company_disclosure_directory
applicability_level: fund_company
```

该页公开区分基金合同、托管协议、招募说明书和基金产品资料概要等法律文件
分类。该分类结构可作为易方达基金公司级发现入口复用，但不能据此推定各文
件已完整收集，也不能推定网站允许自动化批量留存或再分发。

### 3.3 CSRC Public-Fund Disclosure Platform

```text
page_title: 公募基金-资本市场统一信息披露平台
publication_date: not_stated
official_url: http://eid.csrc.gov.cn/fund/disclose/index.html
linked_pdf_url: none
classification: regulator_disclosure_directory
applicability_level: data_source
```

该中国证监会平台公开提供“净值信息”“公告信息”“主体信息”等入口。易方
达基金详情页中的风险提示同时声明，基金合同、招募说明书和基金产品资料概
要已通过该平台和基金管理人网站公开披露。本次未在该动态平台内对 `012922`
逐条检索或交叉比对，因此不能把平台入口本身解释为具体材料已接收或已验证。

## 4. Official Document-Link Metadata

以下各项只记录易方达官网文章页暴露的标题、日期和 PDF 链接。PDF 未下载、
未哈希、未解析。

### 4.1 Current Fund Contract

```text
page_title: 易方达全球成长精选混合型证券投资基金（QDII）基金合同 - 基金合同 - 易方达基金管理有限公司
document_title: 易方达全球成长精选混合型证券投资基金（QDII）基金合同
publication_date: 2026-04-30
official_url: https://www.efunds.com.cn/c/799/799583.shtml
pdf_url: https://cdn.efunds.com.cn/owch/data/bulletin/20260430/易方达全球成长精选混合型证券投资基金（QDII）基金合同.pdf
classification: 基金合同
applicability_level: parent_fund
```

该材料按标题适用于母基金层，不应为同一母基金下每个份额类别重复认证。
任何后续版本变化仍需版本化记录；仅有链接元数据不能证明合同正文具体条款。

### 4.2 Current Updated Prospectus

```text
page_title: 易方达全球成长精选混合型证券投资基金（QDII）更新的招募说明书 - 招募说明书 - 易方达基金管理有限公司
document_title: 易方达全球成长精选混合型证券投资基金（QDII）更新的招募说明书
publication_date: 2026-06-26
official_url: https://www.efunds.com.cn/c/804/804846.shtml
pdf_url: https://cdn.efunds.com.cn/owch/data/bulletin/20260626/易方达全球成长精选混合型证券投资基金（QDII）更新的招募说明书.pdf
classification: 招募说明书
applicability_level: parent_fund
```

该材料按标题适用于母基金层。它可能包含估值、收益分配、外汇和信息披露条
款，但本次没有读取 PDF 正文，因此这些内容均为待核实项，不能由文件类型
反推为已证明。

### 4.3 Current C-Class RMB Product Summary

```text
page_title: 易方达全球成长精选混合型证券投资基金（QDII）（易方达全球成长精选混合（QDII）C(人民币份额)）基金产品资料概要更新 - 基金产品资料概要 - 易方达基金管理有限公司
document_title: 易方达全球成长精选混合型证券投资基金（QDII）（易方达全球成长精选混合（QDII）C(人民币份额)）基金产品资料概要更新
publication_date: 2026-06-18
official_url: https://www.efunds.com.cn/c/804/804318.shtml
pdf_url: https://cdn.efunds.com.cn/owch/data/bulletin/20260618/易方达全球成长精选混合型证券投资基金（QDII）（易方达全球成长精选混合（QDII）C(人民币份额)）基金产品资料概要更新.pdf
classification: 基金产品资料概要
applicability_level: share_class
```

该标题明确对应 `012922` 所属的 C 类人民币份额，属于份额级材料。它不能
替代母基金合同、招募说明书或历史公司行动材料。

### 4.4 Custody Agreement

```text
page_title: 易方达全球成长精选混合型证券投资基金（QDII）托管协议 - 托管协议 - 易方达基金管理有限公司
document_title: 易方达全球成长精选混合型证券投资基金（QDII）托管协议
publication_date: 2023-07-08
official_url: https://www.efunds.com.cn/c/692/692532.shtml
pdf_url: https://cdn.efunds.com.cn/owch/data/bulletin/20230708/易方达全球成长精选混合型证券投资基金（QDII）托管协议.pdf
classification: 托管协议
applicability_level: parent_fund
```

该材料按标题适用于母基金层。官网元数据还显示存在 `2021-12-13` 的初始
版本，但本目录未把未逐页核实的历史版本扩展为完整版本链。

## 5. Evidence-Layer Reuse Assessment

| 层级 | 本次已核实元数据 | 可复用范围 | 不得推定 |
| --- | --- | --- | --- |
| 数据源级 | 中国证监会公募基金披露平台入口 | 可作为监管披露入口一次登记 | 具体 `012922` 材料已接收、数据许可、留存权或字段语义 |
| 基金公司级 | 易方达官网及信息披露分类入口 | 可为易方达旗下产品复用发现路径 | 全量完整性、稳定接口、自动抓取或再分发许可 |
| 母基金级 | 基金合同、招募说明书、托管协议的官方文章页与 PDF 链接 | 同一母基金下份额类别共享；按版本维护 | PDF 正文条款已核实、母基金代码已建立 |
| 份额级 | `012922` 基金详情和 C 类人民币份额资料概要链接 | 仅用于该精确份额身份和份额级材料发现 | 其他份额类别适用性或跨币种等价性 |
| 事件级 | 本次未登记具体分红、拆分、转换或修订事件 | none | 无事件、事件清单完整或公司行动闭环 |

## 6. Critical Gaps And Uncertainties

1. `parent_fund_code` 和 `classification_code` 未由已核实官方元数据明确建立。
2. 未取得明确允许自动化批量抓取、长期本地留存、再处理或再分发的许可条款；
   网站公开披露不能替代这些权利证明。
3. 当前文章页日期只能记录为网站声明的 publication date，不能证明每条历史
   净值或公司行动的 `first_visible_datetime`。
4. 未取得官方、版本化的单位净值、累计净值或 adjusted/total-return NAV
   字段字典，也未取得修订、撤回和更正语义。
5. 未调用基金分红或其他公司行动接口，未建立从成立日至共同截止日的完整事
   件清单，也不存在 authoritative no-event 证明。
6. 未读取 PDF 正文，因而未核实净值估值日、公布延迟、时区、汇率来源、换汇
   顺序、收益分配、拆分或份额转换规则。
7. 未在中国证监会动态披露平台内完成对上述文章和 PDF 的逐条交叉核验。
8. 未下载、哈希或保存任何源内容，因此链接目标的字节身份、长期可访问性和
   后续变更均未固定。

## 7. Preserved Formal State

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
