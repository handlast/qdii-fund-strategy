from __future__ import annotations

import json
from pathlib import Path

from scripts.extract_policy_derived_features import (
    DERIVED_VERSION,
    build_derived_records,
    compute_stats,
    extract_applicable_scope,
    extract_doc_features,
    extract_policy_delta,
    load_snapshot_index,
)


def _claim(
    evidence: str,
    *,
    action: str = "部署实施",
    target_raw: str = "",
    scope: str = "",
    claim_id: str = "claim-1",
) -> dict:
    spans = [{"text": evidence, "start": 0, "end": len(evidence)}] if evidence else []
    return {
        "claim_id": claim_id,
        "doc_id": "doc-1",
        "status": "observed",
        "action": action,
        "target_raw": target_raw,
        "scope": scope,
        "evidence_spans": spans,
    }


def _delta(evidence: str, *, action: str = "部署实施") -> dict:
    return extract_policy_delta(_claim(evidence, action=action))


# --- policy_delta ----------------------------------------------------------


def test_delta_numeric_raise_is_positive():
    result = _delta("单台最高报废补贴额由6万元提高到8万元")
    assert result["value"] == 1
    assert result["trigger"]["rule"] == "numeric"
    assert "由6万元提高到8万元" in result["trigger"]["matched"]


def test_delta_numeric_raise_across_units_is_positive():
    result = _delta("上限由6个提高至12个")
    assert result["value"] == 1
    assert result["trigger"]["rule"] == "numeric"


def test_delta_numeric_adjust_down_is_negative():
    result = _delta("由8万元调整为6万元")
    assert result["value"] == -1
    assert result["trigger"]["rule"] == "numeric"


def test_delta_goal_statement_is_zero():
    result = _delta("各地要以案卷评议为契机，提高办案质量。")
    assert result["value"] == 0
    assert result["trigger"]["rule"] == "goal"


def test_delta_no_marginal_word_is_null():
    result = _delta("各地要开展监督抽查工作，及时报送结果。")
    assert result["value"] is None
    assert result["trigger"] is None


def test_delta_positive_word_is_positive():
    result = _delta("扩大报废补贴范围，提高报废补贴标准。")
    assert result["value"] == 1
    assert result["trigger"]["rule"] == "positive-word"


def test_delta_cancel_without_object_is_null_with_hint():
    result = _delta("北京六马科技股份有限公司等10家企业未通过核验，取消资格。")
    assert result["value"] is None
    assert any("取消" in hint for hint in result["review_hints"])


def test_delta_negated_keyword_is_null_with_hint():
    result = _delta("不得降低补贴标准。")
    assert result["value"] is None
    assert any("negated" in hint for hint in result["review_hints"])


def test_delta_conflicting_keywords_is_null_with_hint():
    result = _delta("取消补贴，提高补贴标准。")
    assert result["value"] is None
    assert any("conflicting" in hint for hint in result["review_hints"])


def test_delta_falls_back_to_action_when_evidence_empty():
    result = extract_policy_delta(_claim("", action="提高补贴标准"))
    assert result["value"] == 1
    assert result["trigger"]["source"] == "action"


def test_delta_year_range_is_not_numeric_delta():
    result = _delta("补贴实施期限由2024年调整到2025年")
    assert result["value"] is None
    result = _delta("补贴实施期限由2024调整到2025")
    assert result["value"] is None


def test_delta_negative_word_is_negative():
    result = _delta("降低补贴标准")
    assert result["value"] == -1
    assert result["trigger"]["rule"] == "negative-word"


def test_delta_cancel_with_object_is_negative():
    result = _delta("取消补贴")
    assert result["value"] == -1


def test_delta_equal_numeric_is_zero():
    result = _delta("由6万元调整为6万元")
    assert result["value"] == 0


def test_delta_standardize_goal_is_zero():
    result = _delta("提高标准化水平")
    assert result["value"] == 0
    assert result["trigger"]["rule"] == "goal"


def test_delta_future_is_not_negation():
    result = _delta("未来三年逐步提高补贴标准")
    assert result["value"] == 1


def test_delta_not_yet_is_negation():
    result = _delta("尚未提高补贴标准")
    assert result["value"] is None
    assert any("negated" in hint for hint in result["review_hints"])


def test_delta_expanded_meeting_is_not_positive():
    result = _delta("召开党组扩大会议部署工作")
    assert result["value"] is None
    assert any("扩大" in hint for hint in result["review_hints"])


# --- attachments -----------------------------------------------------------


def test_attachment_single_hit():
    features = extract_doc_features("正文内容\n附件：2023年全国农产品“三品一标”典型案例名单\n农业农村部办公厅")
    assert features["has_attachment"] is True
    assert features["attachments"] == ["2023年全国农产品“三品一标”典型案例名单"]


def test_attachment_numbered_list():
    features = extract_doc_features(
        "正文内容\n附件：1.2024年抽检任务分配表\n　　2.协助抽样单位信息表\n　　3.计划统计表\n　　农业农村部办公厅"
    )
    assert features["has_attachment"] is True
    assert features["attachments"] == [
        "2024年抽检任务分配表",
        "协助抽样单位信息表",
        "计划统计表",
    ]


def test_attachment_wrapped_continuation_stitched():
    features = extract_doc_features(
        "正文内容\n附件：1.2024年全国肥料质量监督抽查抽检任务分配表\n"
        "　　2.协助抽样单位信息表\n"
        "　　3. _____省（自治区、直辖市）肥料质量监督抽查\n"
        "　　计划统计表\n　　农业农村部办公厅\n　　2024年3月14 日"
    )
    assert features["has_attachment"] is True
    assert features["attachments"] == [
        "2024年全国肥料质量监督抽查抽检任务分配表",
        "协助抽样单位信息表",
        "_____省（自治区、直辖市）肥料质量监督抽查计划统计表",
    ]


def test_attachment_wrapped_continuation_zhifazhengjian_shape():
    # Real shape from 074c5f72 (渔政亮剑2025): item 1 wraps across a line
    # with a full-width indent, items 2-4 are plain; issuer line must stop
    # stitching.
    features = extract_doc_features(
        "正文内容\n附件：1.“中国渔政亮剑2025”指挥部副指挥长、成员及联\n"
        "\u3000\u3000 络员名单\n"
        "\u3000\u3000 2.“中国渔政亮剑2025”力量投入调度汇总表\n"
        "\u3000\u3000 3.“中国渔政亮剑2025”检查事项调度汇总表\n"
        "\u3000\u3000 4.“中国渔政亮剑2025”查办案件调度汇总表\n"
        "\u3000\u3000农业农村部\n\u3000\u30002025年3月25日"
    )
    assert features["has_attachment"] is True
    assert features["attachments"] == [
        "“中国渔政亮剑2025”指挥部副指挥长、成员及联络员名单",
        "“中国渔政亮剑2025”力量投入调度汇总表",
        "“中国渔政亮剑2025”检查事项调度汇总表",
        "“中国渔政亮剑2025”查办案件调度汇总表",
    ]


def test_attachment_issuer_line_is_not_stitched():
    features = extract_doc_features(
        "正文内容\n附件：1.甲名单\n　　农业农村部办公厅\n　　2025年4月17日"
    )
    assert features["attachments"] == ["甲名单"]


def test_attachment_unnumbered_parenthetical_continuation():
    # Real shape from 89683297: 附件：…实施方案 on its own line, （试行） on
    # the next line, then the issuer line stops stitching.
    features = extract_doc_features(
        "正文内容\n附件：高素质农民培育学用贯通综合试点实施方案\n"
        "（试行）\n农业农村部办公厅\n2024年5月15日"
    )
    assert features["attachments"] == ["高素质农民培育学用贯通综合试点实施方案（试行）"]


def test_attachment_section_heading_is_not_stitched():
    # （一）/（二） section headings must never be stitched into a title.
    features = extract_doc_features(
        "正文内容\n附件：试点工作要点\n（一）总体要求\n（二）重点任务"
    )
    assert features["attachments"] == ["试点工作要点"]


def test_attachment_unnumbered_midword_wrap_stitched():
    # Real shape from 29d3dece: a single unnumbered attachment whose title
    # wraps mid-word (实施情\n况汇总表) must be stitched, and the embedded
    # 附件 content header must stop stitching.
    features = extract_doc_features(
        "正文内容\n附件：2026年规范兽药使用专项整治巩固提升行动实施情\n"
        "况汇总表\n附件\n2026年规范兽药使用专项整治巩固提升行动实施情况汇总表\n"
        "（截至2026年XX月XX日）"
    )
    assert features["attachments"] == ["2026年规范兽药使用专项整治巩固提升行动实施情况汇总表"]


def test_attachment_unnumbered_wrap_stops_at_issuer_line():
    features = extract_doc_features(
        "正文内容\n附件：XX专项整治实施情\n况汇总表\n农业农村部办公厅\n2026年4月1日"
    )
    assert features["attachments"] == ["XX专项整治实施情况汇总表"]


def test_attachment_complete_title_ignores_annotation_line():
    # A first line that already looks complete (…案卷情况) must not continue
    # onto an annotation like （排名不分先后）.
    features = extract_doc_features(
        "正文内容\n附件：2024年全国渔政执法案卷评议质量突出案卷情况\n（排名不分先后）\n1.北京"
    )
    assert features["attachments"] == ["2024年全国渔政执法案卷评议质量突出案卷情况"]


def test_attachment_unnumbered_second_title_not_merged():
    # Two unnumbered attachment titles on consecutive lines: the first already
    # ends with a strong suffix, so the second must not be stitched onto it.
    features = extract_doc_features("正文内容\n附件：甲监测表\n乙统计表")
    assert features["attachments"] == ["甲监测表"]


def test_attachment_unnumbered_wrap_stops_at_date_line():
    # Conservative residual: an incomplete first line followed by a date line
    # stays as-is (no fabricated stitching).
    features = extract_doc_features("正文内容\n附件：XX实施情\n2024年12月4日")
    assert features["attachments"] == ["XX实施情"]


def test_attachment_list_on_following_lines():
    features = extract_doc_features(
        "正文内容\n附件：\n1.甲名单\n2.乙名单\n农业农村部办公厅"
    )
    assert features["has_attachment"] is True
    assert features["attachments"] == ["甲名单", "乙名单"]


def test_attachment_none():
    features = extract_doc_features("本通知无附件，正文到此结束。")
    assert features["has_attachment"] is False
    assert features["attachments"] == []


def test_inline_attachment_reference_is_not_header():
    features = extract_doc_features("抽检结果见附件1）。请按时报送附件材料。")
    assert features["has_attachment"] is False


# --- legal_basis -----------------------------------------------------------


def test_legal_basis_single_citation():
    features = extract_doc_features("根据《中华人民共和国动物防疫法》开展监督检查。")
    assert features["legal_basis"] == ["中华人民共和国动物防疫法"]


def test_legal_basis_multiple_citations():
    features = extract_doc_features(
        "依据《中华人民共和国动物防疫法》开展检查，按照《生猪屠宰管理条例》执行。"
    )
    assert features["legal_basis"] == ["中华人民共和国动物防疫法", "生猪屠宰管理条例"]


def test_legal_basis_chained_citations():
    features = extract_doc_features(
        "根据《全国生猪遗传改良计划（2021—2035年）》、《全国奶牛遗传改良计划（2021—2035年）》、"
        "《全国肉牛遗传改良计划（2021—2035年）》及相关规定，开展遴选核验。"
    )
    assert features["legal_basis"] == [
        "全国生猪遗传改良计划（2021—2035年）",
        "全国奶牛遗传改良计划（2021—2035年）",
        "全国肉牛遗传改良计划（2021—2035年）",
    ]


def test_legal_basis_five_law_chain_zhifazhengjian_shape():
    # Real shape from 074c5f72: five chained laws after 按照, and the
    # later 《“中国渔政亮剑2025”系列专项执法行动方案》 (我部研究制定了) must
    # not be captured as a superior-document citation.
    features = extract_doc_features(
        "按照《中华人民共和国渔业法》、《中华人民共和国长江保护法》、"
        "《中华人民共和国黄河保护法》、《中华人民共和国野生动物保护法》、"
        "《中华人民共和国海上交通安全法》等规定，我部研究制定了"
        "《“中国渔政亮剑2025”系列专项执法行动方案》。现印发你们。"
    )
    assert features["legal_basis"] == [
        "中华人民共和国渔业法",
        "中华人民共和国长江保护法",
        "中华人民共和国黄河保护法",
        "中华人民共和国野生动物保护法",
        "中华人民共和国海上交通安全法",
    ]


def test_legal_basis_and_and_yiji_joiners():
    features = extract_doc_features("依据《甲办法》和《乙办法》以及《丙规定》执行。")
    assert features["legal_basis"] == ["甲办法", "乙办法", "丙规定"]


def test_legal_basis_later_title_not_in_chain():
    features = extract_doc_features(
        "按照《农业农村部关于实施养殖业节粮行动的意见》要求，我部制定了《养殖业节粮行动实施方案》。"
    )
    assert features["legal_basis"] == ["农业农村部关于实施养殖业节粮行动的意见"]


def test_legal_basis_trigger_without_title_is_not_citation():
    features = extract_doc_features("根据实际情况和监测结果，组织分析研判。")
    assert features["legal_basis"] == []


def test_legal_basis_none():
    features = extract_doc_features("为加强监督管理，现就有关事项通知如下。")
    assert features["legal_basis"] == []


def test_legal_basis_shorthand_reference_is_not_citation():
    # 《通知》/《导则》 after 按照 are shorthand for a document already named
    # earlier in the body, not a superior-document citation (real defects
    # found in c9c0e868 / 9d72a815 / eb4cd732).
    features = extract_doc_features(
        "按照《农业农村部办公厅、财政部办公厅关于开展2025年渔业绿色循环发展项目申报的通知》"
        "（农办渔〔2025〕11号，以下简称《通知》）要求，各地按照《通知》要求组织实施。"
    )
    assert features["legal_basis"] == [
        "农业农村部办公厅、财政部办公厅关于开展2025年渔业绿色循环发展项目申报的通知"
    ]


def test_legal_basis_shorthand_daozhe_is_not_citation():
    features = extract_doc_features("按照《导则》要求，各地以县（市）为单位申报项目。")
    assert features["legal_basis"] == []


def test_legal_basis_whitespace_between_trigger_and_title():
    # Real shape from 95048042: 依据 + newline + full-width indent before 《.
    features = extract_doc_features(
        "依据\n\u3000\u3000《中华人民共和国安全生产法》\n\u3000\u3000《中华人民共和国畜牧法》"
        "\n\u3000\u3000《畜禽规模养殖污染防治条例》等规定，制定本指南。"
    )
    assert features["legal_basis"] == [
        "中华人民共和国安全生产法",
        "中华人民共和国畜牧法",
        "畜禽规模养殖污染防治条例",
    ]


def test_legal_basis_whitespace_chain_stops_at_prose():
    # A blank-separated 《》 only continues the chain when the next non-blank
    # char is another 《; prose between citations breaks it.
    features = extract_doc_features(
        "依据《中华人民共和国安全生产法》\n\u3000\u3000我部制定了《畜禽粪污处理技术指南》。"
    )
    assert features["legal_basis"] == ["中华人民共和国安全生产法"]


def test_legal_basis_whitespace_chain_stops_at_parenthetical():
    # Real shape from 95048042: a （GB/T …） suffix after 《术语》 breaks the
    # whitespace chain; standards are not superior documents.
    features = extract_doc_features(
        "依据《畜禽养殖环境与废弃物管理术语》（GB/T 24543）\n\u3000\u3000"
        "《呼吸防护 长管呼吸器》（GB 6220）等规定执行。"
    )
    assert features["legal_basis"] == ["畜禽养殖环境与废弃物管理术语"]


def test_legal_basis_full_titles_still_extracted_after_guard():
    features = extract_doc_features(
        "依据《甲办法》和《乙办法》以及《丙规定》执行，按照《通知》要求推进。"
    )
    assert features["legal_basis"] == ["甲办法", "乙办法", "丙规定"]


def test_legal_basis_only_first_600_chars():
    body = "根据《动物防疫法》开展检查。" + ("后续内容。" * 200)
    features = extract_doc_features(body)
    assert features["legal_basis"] == ["动物防疫法"]


# --- applicable_scope ------------------------------------------------------


def test_scope_conditional():
    result = extract_applicable_scope(_claim("符合条件的补贴申请可以申报", target_raw="补贴申请"))
    assert result["value"] == "conditional"
    assert result["triggers"][0]["marker"] == "符合条件的"


def test_scope_all():
    result = extract_applicable_scope(_claim("所有渔船都要登记", target_raw="渔船"))
    assert result["value"] == "all"


def test_scope_pilot():
    result = extract_applicable_scope(_claim("试点县先行开展", target_raw="试点县"))
    assert result["value"] == "pilot"


def test_scope_null():
    result = extract_applicable_scope(_claim("开展监督抽查"))
    assert result["value"] is None
    assert result["triggers"] == []


def test_scope_demonstration_effect_is_not_pilot():
    result = extract_applicable_scope(_claim("发挥示范带动作用，推广典型案例"))
    assert result["value"] is None


def test_scope_ownership_is_not_all():
    result = extract_applicable_scope(_claim("及时上传车辆所有权人的营业执照", target_raw="从事运输的单位和个人"))
    assert result["value"] is None
    assert result["triggers"] == []


# --- end-to-end ------------------------------------------------------------


def _mini_manifest(tmp_path: Path) -> tuple[Path, Path]:
    raw_root = tmp_path / "raw"
    raw_root.mkdir()
    html_file = raw_root / "snap-1.htm"
    html_file.write_text(
        "<html><body><div class='article-content'>"
        "根据《中华人民共和国动物防疫法》开展监督检查。"
        "提高补贴标准至每户500元。符合条件的养殖场户可申报。"
        "附件：申报名单"
        "</div></body></html>",
        encoding="utf-8",
    )
    snapshot_path = tmp_path / "snapshots.jsonl"
    snapshot_path.write_text(
        json.dumps(
            {
                "snapshot_id": "snap-1",
                "raw_path": "snap-1.htm",
                "content_hash": "x",
                "retrieved_at": "2026-08-09T00:00:00+00:00",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    record = {
        "record_id": "probe:rec-1",
        "snapshot_id": "snap-1",
        "claims": [
            _claim(
                "提高补贴标准至每户500元，符合条件的养殖场户可申报。",
                action="提高补贴标准",
                target_raw="养殖场户",
                scope="提高补贴标准",
                claim_id="claim-1",
            ),
            _claim(
                "加强日常监管。",
                action="加强监管",
                target_raw="养殖场户",
                scope="加强监管",
                claim_id="claim-2",
            ),
        ],
    }
    manifest_path = tmp_path / "manifest.jsonl"
    manifest_path.write_text(
        json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return snapshot_path, manifest_path


def test_end_to_end_build_and_stats(tmp_path):
    snapshot_path, manifest_path = _mini_manifest(tmp_path)
    raw_root = tmp_path / "raw"
    snapshot_index = load_snapshot_index(snapshot_path)
    records = [json.loads(line) for line in manifest_path.read_text(encoding="utf-8").splitlines()]
    derived, docs_total = build_derived_records(records, snapshot_index, raw_root)

    assert docs_total == 1
    assert len(derived) == 2
    record = derived[0]
    assert record["record_id"].startswith("derived:")
    assert record["derived_version"] == DERIVED_VERSION
    assert record["claim_id"] == "claim-1"
    assert record["doc_id"] == "doc-1"
    assert record["policy_delta"] == 1
    assert record["has_attachment"] is True
    assert record["attachments"] == ["申报名单"]
    assert record["legal_basis"] == ["中华人民共和国动物防疫法"]
    assert record["applicable_scope"] == "conditional"

    stats = compute_stats(derived, source_manifest="manifest.jsonl", docs_total=docs_total)
    assert stats["claim_records"] == 2
    assert stats["docs_total"] == 1
    assert stats["policy_delta"]["+1"] == 1
    assert stats["policy_delta"]["null"] == 1
    assert stats["attachments"]["docs_with_attachment"] == 1
    assert stats["legal_basis"]["docs_with_legal_basis"] == 1
    assert stats["applicable_scope"]["conditional"] == 1
    assert stats["applicable_scope"]["null"] == 1
    assert set(stats.keys()) >= {
        "derived_version",
        "source_manifest",
        "claim_records",
        "docs_total",
        "policy_delta",
        "attachments",
        "legal_basis",
        "applicable_scope",
        "review_hints",
    }


def test_record_id_is_deterministic(tmp_path):
    snapshot_path, manifest_path = _mini_manifest(tmp_path)
    raw_root = tmp_path / "raw"
    snapshot_index = load_snapshot_index(snapshot_path)
    records = [json.loads(line) for line in manifest_path.read_text(encoding="utf-8").splitlines()]
    first, _ = build_derived_records(records, snapshot_index, raw_root)
    second, _ = build_derived_records(records, snapshot_index, raw_root)
    assert [r["record_id"] for r in first] == [r["record_id"] for r in second]


def test_observed_only_and_non_observed_skipped(tmp_path):
    snapshot_path, manifest_path = _mini_manifest(tmp_path)
    raw_root = tmp_path / "raw"
    snapshot_index = load_snapshot_index(snapshot_path)
    records = [json.loads(line) for line in manifest_path.read_text(encoding="utf-8").splitlines()]
    records[0]["claims"][1]["status"] = "ambiguous"
    derived, _ = build_derived_records(records, snapshot_index, raw_root)
    assert [r["claim_id"] for r in derived] == ["claim-1"]


# --- generalization verification script -----------------------------------


def _mini_corpus(tmp_path: Path) -> dict[str, Path]:
    """One candidate with an attachment + legal basis; one clean candidate."""
    raw_root = tmp_path / "raw"
    raw_root.mkdir()
    html = {
        "aaaa0001": "<html><body><div class='article-content'>根据《中华人民共和国动物防疫法》开展检查。"
        "附件：申报名单</div></body></html>",
        "bbbb0002": "<html><body><div class='article-content'>为加强管理，现通知如下。</div></body></html>",
    }
    for name, body in html.items():
        (raw_root / f"{name}.htm").write_text(body, encoding="utf-8")

    def _candidate(prefix: str, title: str, date_: str) -> dict:
        sid = prefix + "0" * 56
        return {
            "candidate_id": sid,
            "document_snapshot_id": sid,
            "source_id": "moa_policy",
            "title": title,
            "published_at": date_,
            "research_only": True,
            "official_evidence": False,
        }

    def _snapshot(prefix: str) -> dict:
        return {
            "snapshot_id": prefix + "0" * 56,
            "raw_path": f"{prefix}.htm",
            "content_hash": "x",
            "retrieved_at": "2026-08-09T00:00:00+00:00",
            "research_only": True,
            "official_evidence": False,
        }

    candidates = tmp_path / "candidates.jsonl"
    snapshots = tmp_path / "snapshots.jsonl"
    candidates.write_text(
        json.dumps(_candidate("aaaa0001", "甲通知", "2024-06-01"), ensure_ascii=False) + "\n"
        + json.dumps(_candidate("bbbb0002", "乙通知", "2024-09-01"), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    snapshots.write_text(
        json.dumps(_snapshot("aaaa0001"), ensure_ascii=False) + "\n"
        + json.dumps(_snapshot("bbbb0002"), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return {"raw_root": raw_root, "candidates": candidates, "snapshots": snapshots}


def test_generalization_script_smoke(tmp_path, monkeypatch):
    import scripts.verify_policy_derived_generalization as module

    # The fixed 12-doc sample expectations target real corpus documents; the
    # smoke test exercises the CLI shell + full-coverage path only.
    monkeypatch.setattr(module, "SAMPLE_EXPECTATIONS", {})
    paths = _mini_corpus(tmp_path)
    report = tmp_path / "report.md"
    exit_code = module.main(
        [
            "--candidates", str(paths["candidates"]),
            "--snapshots", str(paths["snapshots"]),
            "--raw-root", str(paths["raw_root"]),
            "--report", str(report),
        ]
    )
    assert exit_code == 0
    body = report.read_text(encoding="utf-8")
    import re

    assert re.search(r"\d+-doc assertion: \d+/\d+ passed \(OK\)", body)
    assert "docs: 2" in body
    assert "with_attachment: 1" in body
    assert "with_legal_basis: 1" in body
    assert "extract_errors: 0" in body
